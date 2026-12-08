from psycopg import AsyncConnection
from psycopg.rows import class_row

from buddies.core.identity import hash_token, new_token
from buddies.core.models import Member, Unknown


_SELECT = """
select m.id, m.name, m.scopes, m.blocked_at is not null as blocked,
       array(select t.name from team_members tm join teams t on t.id = tm.team_id
             where tm.member_id = m.id order by t.name) as teams
from members m
"""


async def add(conn: AsyncConnection, name: str, scopes: list[str]) -> str:
    """Create a member and return their token. Only its digest is stored, so it cannot be shown again."""
    token = new_token()
    await conn.execute(
        "insert into members (name, token_hash, scopes) values (%s, %s, %s)",
        (name, hash_token(token), scopes),
    )
    return token


async def by_token(conn: AsyncConnection, token: str) -> Member | None:
    """Whose token this is. A blocked member's token is nobody's."""
    async with conn.cursor(row_factory=class_row(Member)) as cur:
        await cur.execute(_SELECT + "where m.token_hash = %s and m.blocked_at is null", (hash_token(token),))
        return await cur.fetchone()


async def by_name(conn: AsyncConnection, name: str) -> Member | None:
    """The member of this name, unless they are blocked."""
    async with conn.cursor(row_factory=class_row(Member)) as cur:
        await cur.execute(_SELECT + "where m.name = %s and m.blocked_at is null", (name,))
        return await cur.fetchone()


async def block(conn: AsyncConnection, name: str) -> None:
    """Refuse a member's token and stop serving what they wrote, until they are unblocked."""
    await _set_blocked(conn, name, "now()")


async def unblock(conn: AsyncConnection, name: str) -> None:
    await _set_blocked(conn, name, "null")


async def _set_blocked(conn: AsyncConnection, name: str, at: str) -> None:
    done = await conn.execute(f"update members set blocked_at = {at} where name = %s", (name,))
    if done.rowcount == 0:
        raise Unknown(f"member {name}")


async def all(conn: AsyncConnection) -> list[Member]:
    async with conn.cursor(row_factory=class_row(Member)) as cur:
        await cur.execute(_SELECT + "order by m.name")
        return await cur.fetchall()
