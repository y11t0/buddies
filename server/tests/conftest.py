import asyncio
import json
import os
from functools import partial
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import contextmanager

import pytest
from psycopg import AsyncConnection, connect
from psycopg.conninfo import make_conninfo
from starlette.testclient import TestClient

from buddies.app import create_app
from buddies.config import Settings
from buddies.core.identity import hash_token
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


@contextmanager
def server(database_url: str, **settings: str) -> Iterator[TestClient]:
    """The server over HTTP on that database, set up as given."""
    app = create_app(Settings(database_url=database_url, **settings)).http_app(stateless_http=True)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def http(database_url: str) -> Iterator[TestClient]:
    """The server over HTTP, on an empty database."""
    with connect(database_url) as setup:
        setup.execute("truncate members, repos, teams cascade")
    with server(database_url) as client:
        yield client


def ask_on(http: TestClient, who: dict[str, str], method: str, **params: object) -> dict:
    """Make an MCP request the way an agent does, as the member whose header is given, and return its result."""
    ask = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    answer = http.post("/mcp", json=ask, headers=who | {"Accept": "application/json, text/event-stream"})
    data = next(line for line in answer.text.splitlines() if line.startswith("data: "))
    return json.loads(data.removeprefix("data: "))["result"]


def call_on(http: TestClient, who: dict[str, str], tool: str, **arguments: object) -> dict:
    """Call a tool as that member's agent, and return its result."""
    return ask_on(http, who, "tools/call", name=tool, arguments=arguments)


@pytest.fixture
def call(http: TestClient) -> Callable[..., dict]:
    return partial(call_on, http)


@pytest.fixture
def signed(http: TestClient, database_url: str) -> Callable[..., dict[str, str]]:
    """Create a member and return the header that signs their requests."""

    def signed(name: str, scopes: tuple[str, ...] = (READ, WRITE)) -> dict[str, str]:
        with connect(database_url) as setup:
            added = setup.execute("insert into members (name, scopes) values (%s, %s) returning id", (name, list(scopes)))
            token = (hash_token(f"{name}-token"), added.fetchone()[0])
            setup.execute("insert into tokens (hash, member_id) values (%s, %s)", token)
        return {"Authorization": f"Bearer {name}-token"}

    return signed
