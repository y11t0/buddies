from collections.abc import Awaitable, Callable

import pytest
from psycopg import AsyncConnection
from starlette.testclient import TestClient

from buddies.core.models import READ, Member, NoAccess
from buddies.store import teams, work

Enroll = Callable[..., Awaitable[Member]]
Signed = Callable[..., dict[str, str]]

SHOP = "github.com/acme/shop"
PAY = "src/billing/pay.ts"
MONEY = "src/lib/money.ts"


def near(conn: AsyncConnection, reader: Member, branch: str, *files: str, seen: tuple = ()) -> Awaitable[list]:
    return work.near(conn, reader, SHOP, branch, list(files), list(seen), limit=5)


@pytest.mark.anyio
async def test_a_teammate_changing_the_same_file_is_reported_once(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace = await enroll("grace")
    await work.edited(conn, grace, SHOP, "grace/cents", [PAY, MONEY])

    [found] = await near(conn, ada, "main", PAY)

    assert (found.member, found.yours, found.branch, found.paths) == ("grace", False, "grace/cents", [PAY])
    assert found.summary is None and found.minutes == 0
    assert await near(conn, ada, "main", PAY, seen=(found.id,)) == []
    assert await near(conn, ada, "main", "README.md") == []


@pytest.mark.anyio
async def test_an_edit_past_showing_is_dropped_with_the_next_one(conn: AsyncConnection, ada: Member) -> None:
    await work.edited(conn, ada, SHOP, "main", [PAY, MONEY])
    await conn.execute("update edits set at = now() - interval '5 hours'")

    await work.edited(conn, ada, SHOP, "main", [PAY])

    assert await (await conn.execute("select path from edits")).fetchall() == [(PAY,)]


@pytest.mark.anyio
async def test_your_own_edits_count_only_from_another_branch(conn: AsyncConnection, ada: Member) -> None:
    await work.edited(conn, ada, SHOP, "main", [PAY])

    assert await near(conn, ada, "main", PAY) == []
    [found] = await near(conn, ada, "ada/refactor", PAY)
    assert found.yours and found.branch == "main"


@pytest.mark.anyio
async def test_an_edit_is_about_one_file_not_every_file_of_that_name(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    await work.edited(conn, await enroll("grace"), SHOP, "main", ["README.md"])

    assert await near(conn, ada, "main", "docs/README.md") == []


@pytest.mark.anyio
async def test_claimed_work_is_reported_with_its_summary_on_file_touch_and_turn_start(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace = await enroll("grace")
    await work.claim(conn, grace, SHOP, "Move payment amounts to integer cents", ["src/billing/"])

    [found] = await near(conn, ada, "main", PAY, "README.md")

    assert (found.member, found.summary, found.paths, found.branch) == (
        "grace",
        "Move payment amounts to integer cents",
        [PAY],
        None,
    )
    assert await near(conn, ada, "main", MONEY) == []
    assert await near(conn, grace, "grace/cents", PAY) == []

    # At the start of a turn (no files yet), teammates' active claims are returned with their paths.
    [at_turn] = await near(conn, ada, "main")
    assert (at_turn.member, at_turn.summary, at_turn.paths) == (
        "grace",
        "Move payment amounts to integer cents",
        ["src/billing/"],
    )
    assert await near(conn, grace, "grace/cents") == []

    [said] = await work.everyone(conn, ada, SHOP)
    assert (said.summary, said.paths) == ("Move payment amounts to integer cents", ["src/billing/"])


@pytest.mark.anyio
async def test_work_stops_being_shown_after_a_few_hours(conn: AsyncConnection, ada: Member, enroll: Enroll) -> None:
    grace = await enroll("grace")
    await work.claim(conn, grace, SHOP, "Move payment amounts to integer cents", ["src/billing/"])
    await work.edited(conn, grace, SHOP, "grace/cents", [PAY])
    await conn.execute("update claims set created_at = created_at - %s", (work.LIVE,))
    await conn.execute("update edits set at = at - %s", (work.LIVE,))

    assert await work.everyone(conn, ada, SHOP) == []

    await work.edited(conn, grace, SHOP, "grace/cents", [PAY])
    [found] = await work.everyone(conn, ada, SHOP)
    assert (found.paths, found.minutes) == ([PAY], 0)
    # A wider window still shows earlier claims from the same day.
    wider = await work.everyone(conn, ada, SHOP, work.LIVE * 2)
    assert [each.summary for each in wider if each.summary] == ["Move payment amounts to integer cents"]


@pytest.mark.anyio
async def test_everyone_lists_each_claim_and_the_files_changed_on_each_branch(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace = await enroll("grace")
    await work.claim(conn, grace, SHOP, "Move payment amounts to integer cents", ["src/billing/"])
    await work.edited(conn, grace, SHOP, "grace/cents", [PAY])
    await work.edited(conn, grace, SHOP, "grace/cents", [MONEY, PAY])
    await work.edited(conn, ada, SHOP, "main", ["README.md"])

    found = await work.everyone(conn, ada, SHOP)

    assert [(each.member, each.yours, each.summary, each.branch, sorted(each.paths)) for each in found] == [
        ("ada", True, None, "main", ["README.md"]),
        ("grace", False, None, "grace/cents", [PAY, MONEY]),
        ("grace", False, "Move payment amounts to integer cents", None, ["src/billing/"]),
    ]


@pytest.mark.anyio
async def test_work_in_a_repo_given_to_other_teams_is_closed(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    await teams.grant(conn, "backend", SHOP)
    grace = await enroll("grace")

    for attempt in (
        work.claim(conn, grace, SHOP, "Move payment amounts to integer cents", []),
        work.edited(conn, grace, SHOP, "main", [PAY]),
        work.everyone(conn, grace, SHOP),
        near(conn, grace, "main", PAY),
    ):
        with pytest.raises(NoAccess):
            await attempt


def test_an_edit_is_noted_and_the_next_agent_is_told(http: TestClient, signed: Signed) -> None:
    ada, grace = signed("ada"), signed("grace")
    edit = {"repo": SHOP, "branch": "grace/cents", "files": [PAY], "editing": True}
    read = {"repo": SHOP, "branch": "main", "files": [PAY]}

    nothing = {"lessons": [], "waiting": [], "work": [], "messages": [], "claimed": False}
    assert http.post("/touch", json=edit, headers=grace).json() == nothing
    told = http.post("/touch", json=read, headers=ada).json()["work"]

    assert [(each["member"], each["branch"], each["paths"]) for each in told] == [("grace", "grace/cents", [PAY])]
    assert http.post("/touch", json=read | {"seen": [told[0]["id"]]}, headers=ada).json()["work"] == []
    assert http.get("/working", params={"repo": SHOP}, headers=ada).json() == {"work": told}
    assert http.get("/working", params={"repo": SHOP, "hours": 24}, headers=ada).json() == {"work": told}
    assert http.get("/working", params={"repo": SHOP, "hours": 0}, headers=ada).status_code == 422
    assert http.get("/working", headers=ada).status_code == 422


def test_touch_reports_whether_the_member_already_claimed_work(
    http: TestClient, signed: Signed, call: Callable[..., dict]
) -> None:
    ada, grace = signed("ada"), signed("grace")
    edit = {"repo": SHOP, "branch": "main", "files": [PAY], "editing": True}

    assert http.post("/touch", json=edit, headers=grace).json()["claimed"] is False
    call(grace, "claim", repo=SHOP, summary="Move amounts to cents", paths=["src/billing/"])
    assert http.post("/touch", json=edit, headers=grace).json()["claimed"] is True

    # At turn start, Ada sees Grace's active claim with its summary.
    [seen_claim] = http.post("/touch", json={"repo": SHOP}, headers=ada).json()["work"]
    assert (seen_claim["member"], seen_claim["summary"], seen_claim["paths"]) == (
        "grace",
        "Move amounts to cents",
        ["src/billing/"],
    )


def test_a_read_only_member_sees_work_and_leaves_none(http: TestClient, signed: Signed) -> None:
    grace, guest = signed("grace"), signed("guest", (READ,))
    edit = {"repo": SHOP, "branch": "main", "files": [PAY], "editing": True}

    http.post("/touch", json=edit, headers=grace)
    reply = http.post("/touch", json=edit, headers=guest).json()
    told = reply["work"]

    assert reply["claimed"] is True
    assert [each["member"] for each in told] == ["grace"]
    assert [each["member"] for each in http.get("/working", params={"repo": SHOP}, headers=grace).json()["work"]] == ["grace"]
