from collections.abc import Awaitable, Callable, Iterator

import pytest
from psycopg import AsyncConnection, connect
from starlette.testclient import TestClient

from buddies.app import create_app
from buddies.config import Settings
from buddies.core.identity import hash_token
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
    ],
)
def test_a_path_entry_covers_a_file(entry: str, file: str) -> None:
    assert covers(entry, file)


@pytest.mark.parametrize("entry", ["src/api/webhooks/stripe", "src/*.ts", "*.py", "docs/**", "", "api"])
def test_a_path_entry_leaves_other_files_alone(entry: str) -> None:
    assert not covers(entry, HANDLER)


@pytest.mark.anyio
async def test_lessons_about_a_file_are_given_once_newest_first(conn: AsyncConnection, ada: Member) -> None:
    old = await records.remember(conn, ada, SHOP, lesson("Verify the signature on raw bytes", HANDLER))
    new = await records.remember(conn, ada, SHOP, lesson("Webhooks are retried for three days", "src/api/webhooks/"))
    await records.remember(conn, ada, SHOP, lesson("Money is stored as integer cents", "src/lib/money.ts"))
    await records.remember(conn, ada, SHOP, lesson("Use pnpm, not npm"))

    assert await records.anchored(conn, ada, SHOP, [HANDLER], seen=[], limit=3) == [new, old]
    assert await records.anchored(conn, ada, SHOP, [HANDLER], seen=[new.id], limit=3) == [old]
    assert await records.anchored(conn, ada, SHOP, ["README.md"], seen=[], limit=3) == []


@pytest.mark.anyio
async def test_a_replaced_lesson_is_not_given(conn: AsyncConnection, ada: Member) -> None:
    old = await records.remember(conn, ada, SHOP, lesson("Verify the signature on the parsed body", HANDLER))
    new = await records.remember(
        conn, ada, SHOP, lesson("Verify the signature on raw bytes", HANDLER, supersedes=old.id)
    )

    assert await records.anchored(conn, ada, SHOP, [HANDLER], seen=[], limit=3) == [new]


@pytest.mark.anyio
async def test_lessons_of_a_repo_given_to_other_teams_are_withheld(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    await teams.grant(conn, "backend", SHOP)
    grace = await enroll("grace")

    with pytest.raises(NoAccess):
        await records.anchored(conn, grace, SHOP, [HANDLER], seen=[], limit=3)


@pytest.fixture
def http(database_url: str) -> Iterator[TestClient]:
    """The server over HTTP, with one member (token `ada-token`) who recorded one lesson about the handler."""
    with connect(database_url) as setup:
        setup.execute("truncate members, repos, teams cascade")
        setup.execute(
            "insert into members (name, token_hash, scopes) values ('ada', %s, %s)",
            (hash_token("ada-token"), [READ, WRITE]),
        )
        setup.execute("insert into repos (remote) values (%s)", (SHOP,))
        setup.execute(
            "insert into records (repo_id, author_id, kind, summary, detail, paths, search)"
            " select r.id, m.id, 'pitfall', 'Verify the signature on raw bytes', 'details', %s, ''"
            " from repos r, members m",
            ([HANDLER],),
        )
    app = create_app(Settings(database_url=database_url)).http_app(stateless_http=True)
    with TestClient(app) as client:
        yield client


def test_the_client_endpoints_need_a_member_token(http: TestClient) -> None:
    ask = {"repo": SHOP, "files": [HANDLER]}

    assert http.get("/whoami").status_code == 401
    assert http.post("/recall", json=ask).status_code == 401
    assert http.post("/recall", json=ask, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_a_member_is_told_who_they_are_and_given_lessons_about_a_file(http: TestClient) -> None:
    ada = {"Authorization": "Bearer ada-token"}

    assert http.get("/whoami", headers=ada).json() == {"name": "ada", "teams": [], "scopes": [READ, WRITE]}
    found = http.post("/recall", json={"repo": "git@github.com:acme/shop.git", "files": [HANDLER]}, headers=ada).json()
    assert [each["summary"] for each in found["lessons"]] == ["Verify the signature on raw bytes"]
    seen = [found["lessons"][0]["id"]]
    assert http.post("/recall", json={"repo": SHOP, "files": [HANDLER], "seen": seen}, headers=ada).json() == {"lessons": []}
    assert http.post("/recall", json={"repo": SHOP, "files": []}, headers=ada).status_code == 422
