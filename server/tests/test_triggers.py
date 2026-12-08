"""A lesson about no file in particular says what text should bring it to an agent."""

from collections.abc import Awaitable, Callable

import pytest
from psycopg import AsyncConnection
from starlette.testclient import TestClient

from buddies.core.models import EVERYONE, Kind, Member, NewRecord
from buddies.store import records

Enroll = Callable[..., Awaitable[Member]]
Signed = Callable[..., dict[str, str]]
Call = Callable[..., dict]

SHOP = "github.com/acme/shop"
BLOG = "github.com/acme/blog"
REFUSED = 'connection to server at "localhost", port 5432 failed'


def lesson(summary: str, **fields) -> NewRecord:
    return NewRecord(kind=Kind.ENVIRONMENT, summary=summary, detail="details", **fields)


@pytest.mark.anyio
async def test_only_lessons_somebody_else_confirmed_are_given_for_a_trigger(
    conn: AsyncConnection, enroll: Enroll
) -> None:
    ada, grace, linus = await enroll("ada"), await enroll("grace"), await enroll("linus")
    database = await records.remember(conn, ada, SHOP, lesson("Start the database first", triggers=[REFUSED]))
    await records.remember(conn, ada, SHOP, lesson("Amounts are integer cents", paths=["src/pay.ts"]))
    vpn = await records.remember(conn, ada, SHOP, lesson("Staging needs the VPN", triggers=["staging-db"]), EVERYONE)

    # Their author has them at once; nobody else until a second member stands behind them.
    assert [found.id for found in await records.triggered(conn, ada, SHOP)] == [vpn.id, database.id]
    assert await records.triggered(conn, linus, SHOP) == []

    await records.confirm(conn, grace, database.id)
    await records.confirm(conn, grace, vpn.id)
    [given] = await records.triggered(conn, linus, BLOG)
    assert (given.id, given.triggers, given.confirmed_by) == (vpn.id, ["staging-db"], ["grace"])
    assert [found.id for found in await records.triggered(conn, linus, SHOP)] == [vpn.id, database.id]

    # The text of a trigger is also what the lesson is found by.
    [searched] = await records.search(conn, linus, SHOP, "port 5432 failed", limit=1)
    assert searched.id == database.id


def test_an_agent_names_triggers_and_the_hook_is_given_the_lesson(http: TestClient, signed: Signed, call: Call) -> None:
    ada, grace = signed("ada"), signed("grace")
    new = lesson("Use pnpm, not npm").model_dump(mode="json") | {"triggers": ["npm   install", REFUSED]}

    written = call(grace, "remember", repo=SHOP, lesson=new)["structuredContent"]
    assert written["triggers"] == ["npm install", REFUSED]
    assert http.get("/triggered", params={"repo": SHOP}, headers=ada).json() == {"lessons": []}
    call(ada, "confirm", id=written["id"])

    [given] = http.get("/triggered", params={"repo": SHOP}, headers=signed("linus")).json()["lessons"]
    assert (given["summary"], given["triggers"]) == ("Use pnpm, not npm", ["npm install", REFUSED])
    assert http.get("/triggered", params={"repo": SHOP}).status_code == 401

    for refused in (["np"], ["a" * 201], ["one", "two", "three", "four"]):
        assert call(grace, "remember", repo=SHOP, lesson=new | {"triggers": refused})["isError"]
