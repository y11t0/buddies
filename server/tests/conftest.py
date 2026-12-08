import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
from psycopg import AsyncConnection, connect
from psycopg.conninfo import make_conninfo

from buddies.core.models import READ, WRITE, Member
from buddies.store import members, teams
from buddies.store.schema import migrate

ADMIN_URL = os.environ.get("BUDDIES_TEST_DATABASE_URL", "postgresql://buddies:buddies@localhost:5432/postgres")
TEST_DATABASE = "buddies_test"


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def database_url() -> str:
    with connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f"drop database if exists {TEST_DATABASE} with (force)")
        admin.execute(f"create database {TEST_DATABASE}")
    url = make_conninfo(ADMIN_URL, dbname=TEST_DATABASE)
    asyncio.run(_migrate(url))
    return url


async def _migrate(url: str) -> None:
    async with await AsyncConnection.connect(url) as conn:
        await migrate(conn)


@pytest.fixture
async def conn(database_url: str) -> AsyncIterator[AsyncConnection]:
    async with await AsyncConnection.connect(database_url) as conn:
        await conn.execute("truncate members, repos, teams cascade")
        yield conn


@pytest.fixture
def enroll(conn: AsyncConnection) -> Callable[..., Awaitable[Member]]:
    """Create a member in the given teams, and return them as their token would identify them."""

    async def enroll(name: str, *team_names: str) -> Member:
        token = await members.add(conn, name, [READ, WRITE])
        for team in team_names:
            await teams.join(conn, team, name)
        return await members.by_token(conn, token)

    return enroll


@pytest.fixture
async def ada(enroll: Callable[..., Awaitable[Member]]) -> Member:
    return await enroll("ada")
