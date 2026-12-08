"""Where each lesson is by its meaning: a vector from the embedding model the server was given.

Kept apart from the migrations, since only a server set up for it needs the
pgvector extension. Nothing here is the only copy of anything: a vector is
worked out from a lesson again whenever it is missing.
"""

from typing import NamedTuple
from uuid import UUID

from psycopg import AsyncConnection


class Vector(NamedTuple):
    """Where a text is by its meaning, and the model that put it there."""

    model: str
    numbers: list[float]

    def __str__(self) -> str:
        """As pgvector reads it."""
        return "[" + ",".join(map(str, self.numbers)) + "]"


# No size is fixed for the vectors and no index is built on them, so any model
# can be used and the nearest lessons are exactly the nearest. A team's lessons
# are few enough to compare a query with each.
_SCHEMA = """
create extension if not exists vector;
create table if not exists record_vectors (
    record_id uuid primary key references records,
    model text not null,
    vector vector not null
)
"""

_LACKING = """
select r.id, r.summary || E'\\n' || r.detail
from live_records r
where not exists (select from record_vectors v where v.record_id = r.id and v.model = %(model)s)
  and (%(before)s::uuid is null or r.id < %(before)s)
order by r.id desc
limit 50
"""

_KEEP = """
insert into record_vectors (record_id, model, vector) values (%s, %s, %s::vector)
on conflict (record_id) do update set model = excluded.model, vector = excluded.vector
"""


async def prepare(conn: AsyncConnection, model: str) -> None:
    """Make room for the vectors, and drop those of a model the server no longer uses."""
    async with conn.transaction():
        await conn.execute("select pg_advisory_xact_lock(hashtext('buddies.migrate'))")
        await conn.execute(_SCHEMA)
        await conn.execute("delete from record_vectors where model <> %s", (model,))


async def lacking(conn: AsyncConnection, model: str, before: UUID | None) -> list[tuple[UUID, str]]:
    """Some lessons in circulation that the model has not placed yet, newest first, with the text it is to place.

    `before` is the last lesson of the batch before this one.
    """
    return await (await conn.execute(_LACKING, {"model": model, "before": before})).fetchall()


async def keep(conn: AsyncConnection, record_id: UUID, vector: Vector) -> None:
    await conn.execute(_KEEP, (record_id, vector.model, str(vector)))
