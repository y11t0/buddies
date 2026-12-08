"""How much one member may write in an hour, so that one agent gone wrong cannot flood the others."""

from psycopg import AsyncConnection

from buddies.core.models import Member, TooMany

# table: (the member's column, the time column, rows allowed in an hour)
HOURLY = {
    "records": ("author_id", "created_at", 30),
    "claims": ("member_id", "created_at", 30),
    "confirmations": ("member_id", "at", 60),
    "messages": ("sender_id", "created_at", 30),
}


async def check(conn: AsyncConnection, member: Member, table: str) -> None:
    who, when, limit = HOURLY[table]
    query = f"select count(*) from {table} where {who} = %s and {when} > now() - interval '1 hour'"
    (written,) = await (await conn.execute(query, (member.id,))).fetchone()
    if written >= limit:
        raise TooMany(limit)
