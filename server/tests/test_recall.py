from collections.abc import Awaitable, Callable

import pytest
from psycopg import AsyncConnection, connect
from starlette.testclient import TestClient

from buddies.core.models import READ, WRITE, Kind, Member, NewRecord, NoAccess
from buddies.core.paths import covers
from buddies.store import records, teams

Enroll = Callable[..., Awaitable[Member]]

SHOP = "github.com/acme/shop"
HANDLER = "src/api/webhooks/stripeHandler.ts"


def lesson(summary: str, *paths: str, **fields) -> NewRecord:
    return NewRecord(kind=Kind.PITFALL, summary=summary, detail="details", paths=list(paths), **fields)


@pytest.mark.parametrize(
    ("entry", "file"),
    [
        (HANDLER, HANDLER),
        ("./src/api/", HANDLER),
        ("src/api", HANDLER),
        ("src/**/*.ts", HANDLER),
        ("src/**", HANDLER),
        ("*.ts", HANDLER),
        ("stripeHandler.ts", HANDLER),
        ("src//api/./webhooks", HANDLER),
    ],
)
def test_a_path_entry_covers_a_file(entry: str, file: str) -> None:
    assert covers(entry, file)


@pytest.mark.parametrize("entry", ["src/api/webhooks/stripe", "src/*.ts", "*.py", "docs/**", "", ".", "./", "api"])
def test_a_path_entry_leaves_other_files_alone(entry: str) -> None:
    assert not covers(entry, HANDLER)


@pytest.mark.anyio
async def test_lessons_about_a_file_are_given_newest_first(conn: AsyncConnection, ada: Member) -> None:
    old = await records.remember(conn, ada, SHOP, lesson("Verify the signature on raw bytes", HANDLER))
    new = await records.remember(conn, ada, SHOP, lesson("Webhooks are retried for three days", "src/api/webhooks/"))
    await records.remember(conn, ada, SHOP, lesson("Money is stored as integer cents", "src/lib/money.ts"))
    await records.remember(conn, ada, SHOP, lesson("Use pnpm, not npm"))

    assert (await records.about(conn, ada, SHOP, [HANDLER])).given == [new, old]
    assert (await records.about(conn, ada, SHOP, ["README.md"])).given == []


@pytest.mark.anyio
async def test_a_lesson_is_found_by_any_way_of_writing_its_path(conn: AsyncConnection, ada: Member) -> None:
    above = ["src", "src/", "./src/api", "./src/api/webhooks/", "src//api", "src/./api/", "src/api/."]
    globs = ["src/**", "src/**/*.ts", "*.ts", "stripe?andler.ts", "[s]rc/api/**", "**/webhooks/*"]
    named = [HANDLER, f"./{HANDLER}", "stripeHandler.ts", "./stripeHandler.ts"]
    others = [".", "./", "api", "src/*.ts", "docs/", "webhooks/stripeHandler.ts", "Src/api"]
    for entry in [*above, *globs, *named, *others]:
        await records.remember(conn, ada, SHOP, lesson(entry, "README.md", entry))
    await records.remember(conn, ada, "github.com/acme/other", lesson("Another repo's", HANDLER))

    found = (await records.about(conn, ada, SHOP, ["docs.md", HANDLER])).given
    assert [each.summary for each in found] == [*above, *globs, *named][::-1]


@pytest.mark.anyio
async def test_a_replaced_lesson_is_not_given(conn: AsyncConnection, ada: Member) -> None:
    old = await records.remember(conn, ada, SHOP, lesson("Verify the signature on the parsed body", HANDLER))
    new = await records.remember(
        conn, ada, SHOP, lesson("Verify the signature on raw bytes", HANDLER, supersedes=old.id)
    )

    assert (await records.about(conn, ada, SHOP, [HANDLER])).given == [new]


@pytest.mark.anyio
async def test_lessons_of_a_repo_given_to_other_teams_are_withheld(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    await teams.grant(conn, "backend", SHOP)
    grace = await enroll("grace")

    with pytest.raises(NoAccess):
        await records.about(conn, grace, SHOP, [HANDLER])


@pytest.fixture
def as_ada(signed: Callable[..., dict[str, str]], database_url: str) -> dict[str, str]:
    """The header that signs Ada's requests, after she recorded one lesson about the handler."""
    header = signed("ada")
    with connect(database_url) as setup:
        setup.execute("insert into repos (remote) values (%s)", (SHOP,))
        setup.execute(
            "insert into records (repo_id, author_id, kind, summary, detail, paths, search)"
            " select r.id, m.id, 'pitfall', 'Verify the signature on raw bytes', 'details', %s, ''"
            " from repos r, members m",
            ([HANDLER],),
        )
    return header


def test_the_client_endpoints_need_a_member_token(http: TestClient) -> None:
    ask = {"repo": SHOP, "files": [HANDLER]}

    assert http.get("/whoami").status_code == 401
    assert http.post("/touch", json=ask).status_code == 401
    assert http.post("/touch", json=ask, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert http.get("/working", params={"repo": SHOP}).status_code == 401


def test_a_member_is_told_who_they_are_and_given_lessons_about_a_file(http: TestClient, as_ada: dict[str, str]) -> None:
    assert http.get("/whoami", headers=as_ada).json() == {"name": "ada", "teams": [], "scopes": [READ, WRITE], "repos": []}
    found = http.post("/touch", json={"repo": "git@github.com:acme/shop.git", "files": [HANDLER]}, headers=as_ada).json()
    assert [each["summary"] for each in found["lessons"]] == ["Verify the signature on raw bytes"]
    seen = [found["lessons"][0]["id"]]
    assert http.post("/touch", json={"repo": SHOP, "files": [HANDLER], "seen": seen}, headers=as_ada).json()["lessons"] == []
    nothing = {"lessons": [], "waiting": [], "work": [], "messages": [], "claimed": False}
    assert http.post("/touch", json={"repo": SHOP}, headers=as_ada).json() == nothing
    assert http.post("/touch", json={"files": [HANDLER]}, headers=as_ada).status_code == 422


def test_decisions_are_listed_and_given_at_turn_start(
    http: TestClient, signed: Callable[..., dict[str, str]], call: Callable[..., dict], database_url: str
) -> None:
    ada, grace = signed("ada"), signed("grace")
    scoped = {"kind": "decision", "summary": "Store amounts in minor units", "detail": "No floats.", "paths": [HANDLER]}
    repo_wide = {"kind": "decision", "summary": "Keep SQL plain without an ORM", "detail": "Direct psycopg."}
    call(grace, "remember", repo=SHOP, lesson=scoped)
    call(grace, "remember", repo=SHOP, lesson=repo_wide)

    listed = http.get("/decisions", params={"repo": SHOP}, headers=ada).json()["lessons"]
    assert [each["summary"] for each in listed] == [
        "Keep SQL plain without an ORM",
        "Store amounts in minor units",
    ]
    assert http.get("/decisions", params={"repo": SHOP, "days": 0}, headers=ada).status_code == 422

    # At turn start, recent and repo-wide decisions arrive without waiting for a file touch.
    turn = http.post("/touch", json={"repo": SHOP}, headers=ada).json()["lessons"]
    assert [each["summary"] for each in turn] == [
        "Keep SQL plain without an ORM",
        "Store amounts in minor units",
    ]

    # Once a file-scoped decision is older than a week, turn start skips it while repo-wide decisions stay.
    with connect(database_url) as setup:
        setup.execute("alter table records disable trigger records_append_only")
        setup.execute("update records set created_at = now() - interval '10 days'")
        setup.execute("alter table records enable trigger records_append_only")
    turn = http.post("/touch", json={"repo": SHOP}, headers=ada).json()["lessons"]
    assert [each["summary"] for each in turn] == ["Keep SQL plain without an ORM"]
    # Touching its file still brings the older file-scoped decision back.
    on_file = http.post("/touch", json={"repo": SHOP, "files": [HANDLER]}, headers=ada).json()["lessons"]
    assert [each["summary"] for each in on_file] == ["Store amounts in minor units"]
