from collections.abc import Awaitable, Callable

import pytest
from psycopg import AsyncConnection
from psycopg.errors import CheckViolation

from buddies.core.models import EVERYONE, CannotSupersede, Kind, Member, NewRecord, NotYourTeam
from buddies.store import records, teams

pytestmark = pytest.mark.anyio

Enroll = Callable[..., Awaitable[Member]]

SHOP = "github.com/acme/shop"
BLOG = "github.com/acme/blog"


def lesson(summary: str, **fields) -> NewRecord:
    return NewRecord(kind=Kind.ENVIRONMENT, summary=summary, detail="details", **fields)


async def test_a_lesson_for_everyone_is_found_in_every_repo(conn: AsyncConnection, enroll: Enroll) -> None:
    ada, grace = await enroll("ada"), await enroll("grace")
    saved = await records.remember(conn, ada, SHOP, lesson("Staging needs the VPN"), team=EVERYONE)

    for repo in (SHOP, BLOG):
        assert await records.search(conn, grace, repo, "staging vpn", limit=3) == [saved]
    assert saved.team == EVERYONE


async def test_a_team_lesson_is_found_in_every_repo_by_its_members_only(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    ada, lin, grace = await enroll("ada", "backend"), await enroll("lin", "backend"), await enroll("grace")
    saved = await records.remember(conn, ada, SHOP, lesson("Services log to stderr as JSON"), team="backend")

    assert await records.search(conn, lin, BLOG, "log json", limit=3) == [saved]
    assert await records.search(conn, grace, BLOG, "log json", limit=3) == []
    assert saved.team == "backend"


async def test_a_repo_lesson_stays_in_its_repo_and_names_no_team(conn: AsyncConnection, ada: Member) -> None:
    saved = await records.remember(conn, ada, SHOP, lesson("Use pnpm, not npm"))
    wider = await records.remember(conn, ada, SHOP, lesson("Use pnpm 9 on every machine"), team=EVERYONE)

    assert await records.search(conn, ada, SHOP, "pnpm", limit=3) == [wider, saved]
    assert await records.search(conn, ada, BLOG, "pnpm", limit=3) == [wider]
    assert saved.team is None


async def test_a_member_cannot_record_for_a_team_they_are_not_in(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    grace = await enroll("grace")

    with pytest.raises(NotYourTeam):
        await records.remember(conn, grace, SHOP, lesson("Services log to stderr as JSON"), team="backend")


async def test_a_lesson_is_replaced_only_from_the_place_it_is_in(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    ada = await enroll("ada", "backend")
    in_repo = await records.remember(conn, ada, SHOP, lesson("Deploys go through Jenkins"))
    for_team = await records.remember(conn, ada, SHOP, lesson("Deploys go through Jenkins"), team="backend")
    for_all = await records.remember(conn, ada, SHOP, lesson("Deploys go through Jenkins"), team=EVERYONE)

    for old, team in ((in_repo, EVERYONE), (for_team, None), (for_all, "backend")):
        with pytest.raises(CannotSupersede):
            await records.remember(conn, ada, SHOP, lesson("Deploys go through Actions", supersedes=old.id), team=team)

    for old, team in ((in_repo, None), (for_team, "backend"), (for_all, EVERYONE)):
        await records.remember(conn, ada, SHOP, lesson("Deploys go through Actions", supersedes=old.id), team=team)
    found = await records.search(conn, ada, SHOP, "deploys", limit=10)
    assert {record.summary for record in found} == {"Deploys go through Actions"}
    assert sorted(record.team or "" for record in found) == ["", "backend", EVERYONE]


async def test_no_team_can_be_called_everyone(conn: AsyncConnection) -> None:
    with pytest.raises(CheckViolation):
        await teams.add(conn, EVERYONE)
