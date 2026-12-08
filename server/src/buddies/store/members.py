from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import class_row

from buddies.core.identity import hash_token, new_token
from buddies.core.models import Member, Unknown


_SELECT = """
select m.id, m.name, m.scopes, m.email, m.blocked_at is not null as blocked,
       array(select t.name from team_members tm join teams t on t.id = tm.team_id
             where tm.member_id = m.id order by t.name) as teams
from members m
"""


async def add(conn: AsyncConnection, name: str, scopes: list[str], email: str | None = None) -> str:
    """Create a member and return their token. Only its digest is stored, so it cannot be shown again."""
    async with conn.transaction():
        added = await conn.execute(
            "insert into members (name, scopes, email) values (%s, %s, %s) returning id",
            (name, scopes, email and email.lower()),
        )
        return await _issue(conn, (await added.fetchone())[0])


async def issue(conn: AsyncConnection, member: Member) -> str:
    """Give a member one more token, as when they sign in on another machine."""
    return await _issue(conn, member.id)


async def reissue(conn: AsyncConnection, name: str) -> str:
    """Drop every token a member has, and return a new one."""
    async with conn.transaction():
        found = await (await conn.execute("select id from members where name = %s", (name,))).fetchone()
        if found is None:
            raise Unknown(f"member {name}")
        await conn.execute("delete from tokens where member_id = %s", found)
        return await _issue(conn, found[0])


async def _issue(conn: AsyncConnection, member_id: UUID) -> str:
    token = new_token()
    await conn.execute("insert into tokens (hash, member_id) values (%s, %s)", (hash_token(token), member_id))
    return token


async def by_token(conn: AsyncConnection, token: str) -> Member | None:
    """Whose token this is. A blocked member's token is nobody's."""
    mine = "where m.id = (select member_id from tokens where hash = %s) and m.blocked_at is null"
    async with conn.cursor(row_factory=class_row(Member)) as cur:
        await cur.execute(_SELECT + mine, (hash_token(token),))
        return await cur.fetchone()


async def by_name(conn: AsyncConnection, name: str) -> Member | None:
    """The member of this name, unless they are blocked."""
    async with conn.cursor(row_factory=class_row(Member)) as cur:
        await cur.execute(_SELECT + "where m.name = %s and m.blocked_at is null", (name,))
        return await cur.fetchone()


async def by_email(conn: AsyncConnection, email: str) -> Member | None:
    """Whose address this is, unless they are blocked."""
    async with conn.cursor(row_factory=class_row(Member)) as cur:
        await cur.execute(_SELECT + "where m.email = %s and m.blocked_at is null", (email.lower(),))
        return await cur.fetchone()


async def set_email(conn: AsyncConnection, name: str, email: str) -> None:
    """Say which address a member signs in with."""
    done = await conn.execute("update members set email = %s where name = %s", (email.lower(), name))
    if done.rowcount == 0:
        raise Unknown(f"member {name}")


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
