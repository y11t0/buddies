from collections.abc import Awaitable, Callable

import pytest
from psycopg import AsyncConnection

from buddies.core.models import Kind, Member, NewRecord, NoAccess, Unknown
from buddies.store import members, records, teams

pytestmark = pytest.mark.anyio

Enroll = Callable[..., Awaitable[Member]]

SHOP = "github.com/acme/shop"
SDK = "github.com/acme/sdk"
LESSON = NewRecord(kind=Kind.PITFALL, summary="Use pnpm, not npm", detail="CI rejects package-lock.json.")


async def test_a_repo_given_to_a_team_is_closed_to_everyone_else(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    await teams.grant(conn, "backend", SHOP)
    ada, grace = await enroll("ada", "backend"), await enroll("grace")
    saved = await records.remember(conn, ada, SHOP, LESSON)

    assert await records.search(conn, ada, SHOP, "pnpm", limit=3) == [saved]
    with pytest.raises(NoAccess) as refused:
        await records.search(conn, grace, SHOP, "pnpm", limit=3)
    assert refused.value.teams == ["backend"]
    with pytest.raises(NoAccess):
        await records.remember(conn, grace, SHOP, LESSON)


async def test_a_repo_given_to_two_teams_is_shared_by_both(conn: AsyncConnection, enroll: Enroll) -> None:
    for name in ("backend", "mobile"):
        await teams.add(conn, name)
        await teams.grant(conn, name, SDK)
    ada, grace = await enroll("ada", "backend"), await enroll("grace", "mobile")
    saved = await records.remember(conn, ada, SDK, LESSON)

    assert await records.search(conn, grace, SDK, "pnpm", limit=3) == [saved]


async def test_an_owner_grant_covers_every_repo_below_it(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    await teams.grant(conn, "backend", "github.com/acme/")
    grace = await enroll("grace")

    for repo in (SHOP, SDK):
        with pytest.raises(NoAccess):
            await records.search(conn, grace, repo, "pnpm", limit=3)
    assert await records.search(conn, grace, "github.com/acme-labs/shop", "pnpm", limit=3) == []


async def test_a_revoked_repo_is_open_again(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    await teams.grant(conn, "backend", SHOP)
    grace = await enroll("grace")

    await teams.revoke(conn, "backend", SHOP)

    assert await records.search(conn, grace, SHOP, "pnpm", limit=3) == []


async def test_a_member_who_leaves_a_team_loses_its_repos(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    await teams.grant(conn, "backend", SHOP)
    await enroll("ada", "backend")

    await teams.leave(conn, "backend", "ada")
    [ada] = await members.all(conn)

    assert ada.teams == []
    with pytest.raises(NoAccess):
        await records.search(conn, ada, SHOP, "pnpm", limit=3)


async def test_teams_list_their_members_and_repos(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    await teams.add(conn, "mobile")
    await enroll("grace", "backend")
    await enroll("ada", "backend", "mobile")
    await teams.grant(conn, "backend", SHOP)

    backend, mobile = await teams.all(conn)

    assert (backend.name, backend.members, backend.repos) == ("backend", ["ada", "grace"], [SHOP])
    assert (mobile.name, mobile.members, mobile.repos) == ("mobile", ["ada"], [])


async def test_only_real_teams_and_members_can_be_joined(conn: AsyncConnection, enroll: Enroll) -> None:
    await teams.add(conn, "backend")
    await enroll("ada")

    with pytest.raises(Unknown, match="team frontend"):
        await teams.join(conn, "frontend", "ada")
    with pytest.raises(Unknown, match="member grace"):
        await teams.join(conn, "backend", "grace")
