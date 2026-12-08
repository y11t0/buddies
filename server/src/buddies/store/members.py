from psycopg import AsyncConnection
from psycopg.rows import class_row

from buddies.core.identity import hash_token, new_token
from buddies.core.models import Member


_SELECT = """
select m.id, m.name, m.scopes,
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
    async with conn.cursor(row_factory=class_row(Member)) as cur:
        await cur.execute(_SELECT + "where m.token_hash = %s", (hash_token(token),))
        return await cur.fetchone()


async def all(conn: AsyncConnection) -> list[Member]:
    async with conn.cursor(row_factory=class_row(Member)) as cur:
        await cur.execute(_SELECT + "order by m.name")
        return await cur.fetchall()
