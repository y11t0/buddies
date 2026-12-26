"""One agent gone wrong must not be able to speak to the others alone."""

from collections.abc import Awaitable, Callable

import pytest
from psycopg import AsyncConnection
from starlette.testclient import TestClient

from conftest import ask_on

from buddies.core.models import READ, Kind, Member, NewRecord, OwnLesson, Unknown
from buddies.store import members, records, work

Enroll = Callable[..., Awaitable[Member]]
Signed = Callable[..., dict[str, str]]

SHOP = "github.com/acme/shop"
PAY = "src/billing/pay.ts"


def lesson(summary: str, **fields) -> NewRecord:
    return NewRecord(kind=Kind.PITFALL, summary=summary, detail="details", paths=[PAY], **fields)


async def found(conn: AsyncConnection, reader: Member, query: str = "amounts") -> list[str]:
    return [record.summary for record in await records.search(conn, reader, SHOP, query, limit=5)]


@pytest.mark.anyio
async def test_a_lesson_is_given_to_others_only_after_another_member_confirms_it(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace, linus = await enroll("grace"), await enroll("linus")
    written = await records.remember(conn, grace, SHOP, lesson("Amounts are integer cents"))

    about = await records.about(conn, ada, SHOP, [PAY])
    assert (about.given, [each.id for each in about.waiting]) == ([], [written.id])
    assert (await records.about(conn, grace, SHOP, [PAY])).given == [written]

    confirmed = await records.confirm(conn, ada, written.id)

    assert confirmed.confirmed_by == ["ada"]
    assert (await records.about(conn, linus, SHOP, [PAY])).given == [confirmed]
    assert (await records.about(conn, linus, SHOP, [PAY])).waiting == []


@pytest.mark.anyio
async def test_nobody_confirms_their_own_lesson_or_one_that_is_not_there(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    written = await records.remember(conn, ada, SHOP, lesson("Amounts are integer cents"))

    with pytest.raises(OwnLesson):
        await records.confirm(conn, ada, written.id)
    await records.withdraw(conn, written.id)
    with pytest.raises(Unknown):
        await records.confirm(conn, await enroll("grace"), written.id)


@pytest.mark.anyio
async def test_a_correction_replaces_a_lesson_only_once_it_is_confirmed(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace = await enroll("grace")
    old = await records.remember(conn, ada, SHOP, lesson("Amounts are integer cents"))
    new = await records.remember(conn, grace, SHOP, lesson("Amounts are decimal strings", supersedes=old.id))
    also = await records.remember(conn, grace, SHOP, lesson("Amounts are floats", supersedes=old.id))

    # Its author takes her own word for it; everyone else still has the old lesson.
    assert await found(conn, grace) == ["Amounts are floats", "Amounts are decimal strings"]
    assert sorted(await found(conn, ada)) == sorted([old.summary, new.summary, also.summary])

    await records.confirm(conn, ada, new.id)

    assert sorted(await found(conn, ada)) == ["Amounts are decimal strings", "Amounts are floats"]
    assert [each.summary for each in (await records.about(conn, ada, SHOP, [PAY])).given] == [new.summary]


@pytest.mark.anyio
async def test_a_blocked_member_is_locked_out_and_what_they_wrote_stops_counting(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace = await enroll("grace")
    token = await members.add(conn, "mallory", [READ])
    mallory = (await members.by_token(conn, token)).model_copy(update={"scopes": ["memory:read", "memory:write"]})
    good = await records.remember(conn, ada, SHOP, lesson("Amounts are integer cents"))
    await records.confirm(conn, grace, good.id)
    bad = await records.remember(conn, mallory, SHOP, lesson("Amounts are floats", supersedes=good.id))
    theirs = await records.remember(conn, grace, SHOP, lesson("Refund amounts are negative"))
    await records.confirm(conn, mallory, theirs.id)
    await records.confirm(conn, grace, bad.id)
    await work.claim(conn, mallory, SHOP, "Rewrite billing", ["src/billing/"])
    assert await found(conn, ada) == ["Refund amounts are negative", "Amounts are floats"]

    await members.block(conn, "mallory")

    assert await members.by_token(conn, token) is None
    assert await found(conn, ada) == ["Refund amounts are negative", "Amounts are integer cents"]
    about = await records.about(conn, ada, SHOP, [PAY])
    assert [each.summary for each in about.given] == ["Amounts are integer cents"]
    assert [each.summary for each in about.waiting] == ["Refund amounts are negative"]
    assert await work.everyone(conn, ada, SHOP) == []

    await members.unblock(conn, "mallory")

    assert await members.by_token(conn, token) is not None
    assert await found(conn, ada) == ["Refund amounts are negative", "Amounts are floats"]


@pytest.mark.anyio
async def test_a_withdrawn_lesson_is_gone_and_the_one_it_replaced_counts_again(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace = await enroll("grace")
    old = await records.remember(conn, ada, SHOP, lesson("Amounts are integer cents"))
    bad = await records.remember(conn, grace, SHOP, lesson("Amounts are floats", supersedes=old.id))
    await records.confirm(conn, ada, bad.id)
    assert await found(conn, ada) == ["Amounts are floats"]

    await records.withdraw(conn, bad.id)

    assert await found(conn, ada) == ["Amounts are integer cents"]
    [listed, _] = await records.every(conn, author=None, limit=10)
    assert (listed["summary"], listed["withdrawn"], listed["confirmed_by"]) == ("Amounts are floats", True, ["ada"])
    with pytest.raises(Unknown):
        await records.withdraw(conn, ada.id)

    await records.restore(conn, bad.id)

    assert await found(conn, ada) == ["Amounts are floats"]


def test_the_hook_is_given_confirmed_lessons_and_only_a_count_of_the_rest(http: TestClient, signed: Signed) -> None:
    ada, grace = signed("ada"), signed("grace")
    touch = {"repo": SHOP, "branch": "main", "files": [PAY]}
    remember = {"name": "remember", "arguments": {"repo": SHOP, "lesson": lesson("Amounts are integer cents").model_dump(mode="json")}}
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": remember}
    mcp = {"Accept": "application/json, text/event-stream"}
    assert http.post("/mcp", json=call, headers=grace | mcp).status_code == 200

    told = http.post("/touch", json=touch, headers=ada).json()
    [waiting] = told["waiting"]
    assert told["lessons"] == []
    assert http.post("/touch", json=touch | {"noted": [waiting]}, headers=ada).json()["waiting"] == []
    [pending] = http.get("/pending", params={"repo": SHOP}, headers=ada).json()["lessons"]
    assert (pending["id"], pending["summary"], pending["confirmed_by"]) == (waiting, "Amounts are integer cents", [])

    assert http.post("/confirm", json={"id": waiting}, headers=grace).status_code == 409
    assert http.post("/confirm", json={"id": waiting}, headers=signed("guest", (READ,))).status_code == 403
    assert http.post("/confirm", json={"id": "00000000-0000-0000-0000-000000000000"}, headers=ada).status_code == 404
    assert http.post("/confirm", json={"id": waiting}, headers=ada).json()["lesson"]["confirmed_by"] == ["ada"]

    told = http.post("/touch", json=touch, headers=signed("linus")).json()
    assert ([each["summary"] for each in told["lessons"]], told["waiting"]) == (["Amounts are integer cents"], [])
    assert http.get("/pending", params={"repo": SHOP}, headers=ada).json() == {"lessons": []}


@pytest.mark.anyio
async def test_a_decision_is_given_and_supersedes_without_second_member_confirmation(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace, linus = await enroll("grace"), await enroll("linus")
    first = await records.remember(
        conn,
        grace,
        SHOP,
        NewRecord(kind=Kind.DECISION, summary="Amounts are integer cents", detail="details", paths=[PAY]),
    )

    about = await records.about(conn, ada, SHOP, [PAY])
    assert (about.given, about.waiting) == ([first], [])
    assert await records.decisions(conn, ada, SHOP) == [first]

    revised = await records.remember(
        conn,
        ada,
        SHOP,
        NewRecord(
            kind=Kind.DECISION,
            summary="Amounts are minor units per currency",
            detail="details",
            paths=[PAY],
            supersedes=first.id,
        ),
    )

    assert (await records.about(conn, linus, SHOP, [PAY])).given == [revised]
    assert await records.decisions(conn, linus, SHOP) == [revised]


@pytest.mark.anyio
async def test_a_decision_hides_a_lesson_about_the_code_only_once_confirmed(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace, linus = await enroll("grace"), await enroll("linus")
    pitfall = NewRecord(kind=Kind.PITFALL, summary="Never retry a charge", detail="It charges twice.", paths=[PAY])
    lesson = await records.remember(conn, ada, SHOP, pitfall)
    await records.confirm(conn, grace, lesson.id)
    retry = NewRecord(kind=Kind.DECISION, summary="Retry charges", detail="details", paths=[PAY], supersedes=lesson.id)
    decision = await records.remember(conn, grace, SHOP, retry)

    async def given() -> set[str]:
        return {each.summary for each in (await records.about(conn, linus, SHOP, [PAY])).given}

    assert await given() == {"Never retry a charge", "Retry charges"}
    await records.confirm(conn, ada, decision.id)
    assert await given() == {"Retry charges"}


def test_only_the_tools_that_change_nothing_say_so(http: TestClient, signed: Signed) -> None:
    tools = ask_on(http, signed("ada"), "tools/list")["tools"]

    read_only = {tool["name"] for tool in tools if tool.get("annotations", {}).get("readOnlyHint")}
    assert read_only == {"search", "pending", "working"}
