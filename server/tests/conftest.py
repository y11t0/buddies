import os
from collections.abc import AsyncIterator

import pytest
from psycopg import AsyncConnection, connect
from psycopg.conninfo import make_conninfo

from buddies.core.models import READ, WRITE, Member
from buddies.store import members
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
    return make_conninfo(ADMIN_URL, dbname=TEST_DATABASE)


@pytest.fixture
async def conn(database_url: str) -> AsyncIterator[AsyncConnection]:
    async with await AsyncConnection.connect(database_url) as conn:
        await migrate(conn)
        await conn.execute("truncate records, repos, members")
        yield conn


@pytest.fixture
async def ada(conn: AsyncConnection) -> Member:
    return await members.by_token(conn, await members.add(conn, "ada", [READ, WRITE]))
