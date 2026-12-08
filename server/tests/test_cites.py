"""A lesson says which lines of code it depends on, so that a reader can be told when they are gone."""

from collections.abc import Callable

import pytest
from psycopg import AsyncConnection
from starlette.testclient import TestClient

from buddies.core.models import Cite, Kind, Member, NewRecord
from buddies.store import records

Signed = Callable[..., dict[str, str]]
Call = Callable[..., dict]

SHOP = "github.com/acme/shop"
PAY = "src/billing/pay.ts"
ROUNDS = "const CENTS_PER_UNIT = 100;\n\treturn Math.round(amount * CENTS_PER_UNIT);"


def lesson(summary: str, **fields) -> NewRecord:
    return NewRecord(kind=Kind.PITFALL, summary=summary, detail="details", paths=[PAY], **fields)


@pytest.mark.anyio
async def test_a_lesson_keeps_the_code_it_cites_and_is_found_by_it(conn: AsyncConnection, ada: Member) -> None:
    cites = [Cite(path=PAY, text=ROUNDS)]
    written = await records.remember(conn, ada, SHOP, lesson("Amounts are integer cents", cites=cites))

    [by_code] = await records.search(conn, ada, SHOP, "cents per unit", limit=5)
    [about] = (await records.about(conn, ada, SHOP, [PAY])).given
    assert by_code == about == written
    assert about.cites == [Cite(path=PAY, text="const CENTS_PER_UNIT = 100;\n    return Math.round(amount * CENTS_PER_UNIT);")]


def test_an_agent_cites_code_and_the_hook_passes_it_on(http: TestClient, signed: Signed, call: Call) -> None:
    ada, grace = signed("ada"), signed("grace")
    new = lesson("Amounts are integer cents").model_dump(mode="json") | {"cites": [{"path": PAY, "text": ROUNDS}]}

    written = call(grace, "remember", repo=SHOP, lesson=new)["structuredContent"]
    assert call(ada, "confirm", id=written["id"])["structuredContent"]["confirmed_by"] == ["ada"]

    [given] = http.post("/touch", json={"repo": SHOP, "files": [PAY]}, headers=signed("linus")).json()["lessons"]
    assert given["cites"] == [{"path": PAY, "text": ROUNDS.replace("\t", "    ")}]
    [searched] = call(ada, "search", repo=SHOP, query="CENTS_PER_UNIT")["structuredContent"]["result"]
    assert searched["cites"] == given["cites"]

    too_many = new | {"cites": [{"path": PAY, "text": "a"}] * 4}
    too_long = new | {"cites": [{"path": PAY, "text": "a" * 301}]}
    assert call(grace, "remember", repo=SHOP, lesson=too_many)["isError"]
    assert call(grace, "remember", repo=SHOP, lesson=too_long)["isError"]
