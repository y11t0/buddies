"""Whoever runs the server can see whether lessons get written, confirmed and given."""

from collections.abc import Awaitable, Callable

import pytest
from psycopg import AsyncConnection, connect
from starlette.testclient import TestClient

from buddies.core.models import Kind, Member, NewRecord
from buddies.store import records

Enroll = Callable[..., Awaitable[Member]]
Signed = Callable[..., dict[str, str]]
Call = Callable[..., dict]

SHOP = "github.com/acme/shop"
PAY = "src/pay.ts"


def lesson(summary: str, **fields) -> NewRecord:
    return NewRecord(kind=Kind.PITFALL, summary=summary, detail="details", **fields)


@pytest.mark.anyio
async def test_every_lesson_is_counted_under_one_state(conn: AsyncConnection, enroll: Enroll) -> None:
    ada, grace = await enroll("ada"), await enroll("grace")
    wrong, good, _, spam = [
        await records.remember(conn, ada, SHOP, lesson(summary)) for summary in ("wrong", "good", "new", "spam")
    ]
    right = await records.remember(conn, grace, SHOP, lesson("right", supersedes=wrong.id))
    await records.confirm(conn, grace, wrong.id)
    await records.confirm(conn, grace, good.id)
    await records.withdraw(conn, spam.id)

    # A correction nobody confirmed has corrected nothing yet.
    assert (await records.counts(conn, 1))["corrected"] == 0
    await records.confirm(conn, ada, right.id)

    assert await records.counts(conn, 1) == {
        "written": 5, "authors": 2, "confirmed": 2, "unconfirmed": 1, "corrected": 1, "withdrawn": 1,
        "given": 0, "lessons": 0, "readers": 0,
    }  # fmt: skip


def test_a_lesson_given_is_counted_once_a_day_for_each_member(
    http: TestClient, signed: Signed, call: Call, database_url: str
) -> None:
    ada, grace, linus = signed("ada"), signed("grace"), signed("linus")

    def written(**fields) -> str:
        new = lesson("Amounts are integer cents", **fields).model_dump(mode="json")
        id = call(ada, "remember", repo=SHOP, lesson=new)["structuredContent"]["id"]
        call(grace, "confirm", id=id)
        return id

    def touch(who: dict[str, str], *seen: str) -> list[str]:
        told = http.post("/touch", json={"repo": SHOP, "files": [PAY], "seen": list(seen)}, headers=who).json()
        return [given["id"] for given in told["lessons"]]

    def given() -> list[tuple[str, str]]:
        with connect(database_url) as conn:
            query = "select record_id::text, m.name from deliveries join members m on m.id = member_id order by 1, 2"
            return conn.execute(query).fetchall()

    about_file, about_command = written(paths=[PAY]), written(triggers=["npm install"])
    assert touch(ada) == touch(linus) == touch(linus) == [about_file]
    # The author's own agents had it anyway.
    assert given() == [(about_file, "linus")]

    # The hook gives a lesson for a trigger by itself and names it in its next call, among ids of other things.
    assert touch(linus, about_file, about_command, "01a2ae7c-7172-77b6-9280-83ec6000e514") == []
    assert touch(grace) == [about_file]
    assert given() == [(about_file, "grace"), (about_file, "linus"), (about_command, "linus")]
