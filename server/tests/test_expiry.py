"""A lesson stops counting when no member has stood behind it for long, and counts again once one does."""

from collections.abc import Awaitable, Callable
from datetime import timedelta

import pytest
from psycopg import AsyncConnection

from buddies.core.models import Kind, Member, NewRecord
from buddies.store import members, records

Enroll = Callable[..., Awaitable[Member]]

SHOP = "github.com/acme/shop"
PAY = "src/billing/pay.ts"


def lesson(summary: str) -> NewRecord:
    return NewRecord(kind=Kind.PITFALL, summary=summary, detail="details", paths=[PAY])


async def found(conn: AsyncConnection, reader: Member) -> list[str]:
    return [record.summary for record in await records.search(conn, reader, SHOP, "amounts", limit=5)]


async def age(conn: AsyncConnection, by: timedelta) -> None:
    """Make every lesson and confirmation this much older. A lesson cannot be changed, so its guard is lifted."""
    await conn.execute("alter table records disable trigger records_append_only")
    await conn.execute("update records set created_at = created_at - %s", (by,))
    await conn.execute("alter table records enable trigger records_append_only")
    await conn.execute("update confirmations set at = at - %s", (by,))


@pytest.mark.anyio
async def test_a_lesson_nobody_stood_behind_for_long_is_neither_found_nor_given(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace = await enroll("grace")
    own = await records.remember(conn, ada, SHOP, lesson("Amounts are integer cents"))
    theirs = await records.remember(conn, grace, SHOP, lesson("Refund amounts are negative"))
    await age(conn, records.LASTS - timedelta(days=1))
    assert await found(conn, ada) == [theirs.summary, own.summary]

    await age(conn, timedelta(days=1))

    assert await found(conn, ada) == [] and await found(conn, grace) == []
    assert await records.about(conn, ada, SHOP, [PAY]) == ([], [])
    assert [row["expired"] for row in await records.every(conn, None, None)] == [True, True]


@pytest.mark.anyio
async def test_a_confirmation_keeps_a_lesson_and_brings_an_expired_one_back(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    grace = await enroll("grace")
    kept = await records.remember(conn, grace, SHOP, lesson("Amounts are integer cents"))
    lost = await records.remember(conn, grace, SHOP, lesson("Refund amounts are negative"))
    await records.confirm(conn, ada, lost.id)
    await age(conn, records.LASTS - timedelta(days=1))

    # Whoever confirmed it before may say again that it still holds.
    await records.confirm(conn, ada, kept.id)
    await records.confirm(conn, ada, kept.id)
    await age(conn, timedelta(days=1))

    assert await found(conn, grace) == [kept.summary]
    assert [each.confirmed_by for each in (await records.about(conn, grace, SHOP, [PAY])).given] == [["ada"]]

    await records.confirm(conn, ada, lost.id)

    assert await found(conn, grace) == [lost.summary, kept.summary]
    assert [row["expired"] for row in await records.every(conn, None, None)] == [False, False]


@pytest.mark.anyio
async def test_a_blocked_members_confirmation_does_not_keep_a_lesson(
    conn: AsyncConnection, ada: Member, enroll: Enroll
) -> None:
    written = await records.remember(conn, ada, SHOP, lesson("Amounts are integer cents"))
    await age(conn, records.LASTS)
    await records.confirm(conn, await enroll("mallory"), written.id)
    assert await found(conn, ada) == [written.summary]

    await members.block(conn, "mallory")

    assert await found(conn, ada) == []
