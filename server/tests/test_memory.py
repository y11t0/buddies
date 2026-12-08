import pytest
from psycopg import AsyncConnection
from psycopg.errors import RaiseException

from buddies.core.models import READ, CannotSupersede, Kind, Member, NewRecord
from buddies.store import members, records

pytestmark = pytest.mark.anyio

SHOP = "github.com/acme/shop"
BLOG = "github.com/acme/blog"


def lesson(summary: str, detail: str = "details", **fields) -> NewRecord:
    return NewRecord(kind=Kind.PITFALL, summary=summary, detail=detail, **fields)


async def test_a_lesson_one_member_records_is_found_by_another(conn: AsyncConnection, ada: Member) -> None:
    saved = await records.remember(
        conn,
        ada,
        SHOP,
        lesson(
            "Migrations must run before the test suite",
            "pytest fails with 'relation does not exist' until `make migrate` has run.",
            paths=["db/migrations/**"],
            evidence="commit 4f1c2aa",
        ),
    )

    [found] = await records.search(conn, ada, SHOP, "pytest relation does not exist", limit=3)

    assert found == saved
    assert found.author == "ada"
    assert found.paths == ["db/migrations/**"]


async def test_lessons_stay_inside_their_repo(conn: AsyncConnection, ada: Member) -> None:
    await records.remember(conn, ada, SHOP, lesson("Use pnpm, not npm"))

    assert await records.search(conn, ada, BLOG, "pnpm", limit=3) == []


async def test_a_newer_lesson_hides_the_one_it_replaces(conn: AsyncConnection, ada: Member) -> None:
    old = await records.remember(conn, ada, SHOP, lesson("Deploys go through Jenkins"))
    new = await records.remember(conn, ada, SHOP, lesson("Deploys go through GitHub Actions", supersedes=old.id))

    found = await records.search(conn, ada, SHOP, "deploys", limit=3)

    assert [record.id for record in found] == [new.id]
    assert found[0].supersedes == old.id


async def test_a_lesson_can_be_replaced_only_once(conn: AsyncConnection, ada: Member) -> None:
    old = await records.remember(conn, ada, SHOP, lesson("Deploys go through Jenkins"))
    await records.remember(conn, ada, SHOP, lesson("Deploys go through GitHub Actions", supersedes=old.id))

    with pytest.raises(CannotSupersede):
        await records.remember(conn, ada, SHOP, lesson("Deploys go through Argo", supersedes=old.id))

    assert len(await records.search(conn, ada, SHOP, "deploys", limit=3)) == 1


async def test_a_lesson_cannot_replace_one_from_another_repo(conn: AsyncConnection, ada: Member) -> None:
    elsewhere = await records.remember(conn, ada, BLOG, lesson("Deploys go through Jenkins"))

    with pytest.raises(CannotSupersede):
        await records.remember(conn, ada, SHOP, lesson("Deploys go through Argo", supersedes=elsewhere.id))


async def test_the_lesson_matching_more_of_the_query_comes_first(conn: AsyncConnection, ada: Member) -> None:
    await records.remember(conn, ada, SHOP, lesson("Redis is required", "Start redis first."))
    best = await records.remember(conn, ada, SHOP, lesson("Redis cache", "Flush the redis cache after a schema change."))

    found = await records.search(conn, ada, SHOP, "redis cache schema", limit=3)

    assert found[0].id == best.id
    assert len(found) == 2


async def test_stored_lessons_cannot_be_edited_or_deleted(conn: AsyncConnection, ada: Member) -> None:
    await records.remember(conn, ada, SHOP, lesson("Use pnpm, not npm"))

    for statement in ("update records set summary = 'x'", "delete from records"):
        with pytest.raises(RaiseException, match="append-only"):
            async with conn.transaction():
                await conn.execute(statement)


async def test_a_token_identifies_its_member_and_nothing_else_does(conn: AsyncConnection) -> None:
    token = await members.add(conn, "grace", [READ])

    grace = await members.by_token(conn, token)

    assert (grace.name, grace.scopes) == ("grace", [READ])
    assert await members.by_token(conn, token + "x") is None
