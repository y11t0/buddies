from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import class_row

from buddies.core.models import Member, NoAccess, Team, Unknown

_ALL = """
select t.name,
       array(select m.name from team_members tm join members m on m.id = tm.member_id
             where tm.team_id = t.id order by m.name) as members,
       array(select g.repo from team_repos g where g.team_id = t.id order by g.repo) as repos
from teams t
order by t.name
"""

# A grant covers a repo when it names it, or names an owner above it.
_HOLDERS = """
select t.name
from team_repos g
join teams t on t.id = g.team_id
where g.repo = %(remote)s or (right(g.repo, 1) = '/' and starts_with(%(remote)s, g.repo))
"""


async def add(conn: AsyncConnection, name: str) -> None:
    await conn.execute("insert into teams (name) values (%s)", (name,))


async def all(conn: AsyncConnection) -> list[Team]:
    async with conn.cursor(row_factory=class_row(Team)) as cur:
        await cur.execute(_ALL)
        return await cur.fetchall()


async def join(conn: AsyncConnection, team: str, member: str) -> None:
    ids = (await _id(conn, "team", team), await _id(conn, "member", member))
    await conn.execute("insert into team_members (team_id, member_id) values (%s, %s) on conflict do nothing", ids)


async def leave(conn: AsyncConnection, team: str, member: str) -> None:
    ids = (await _id(conn, "team", team), await _id(conn, "member", member))
    await conn.execute("delete from team_members where team_id = %s and member_id = %s", ids)


async def grant(conn: AsyncConnection, team: str, repo: str) -> None:
    """Give a repo's memory to a team. `repo` is a normalized remote, or an owner ending in `/`."""
    await conn.execute(
        "insert into team_repos (team_id, repo) values (%s, %s) on conflict do nothing",
        (await _id(conn, "team", team), repo),
    )


async def revoke(conn: AsyncConnection, team: str, repo: str) -> None:
    await conn.execute(
        "delete from team_repos where team_id = %s and repo = %s", (await _id(conn, "team", team), repo)
    )


async def check(conn: AsyncConnection, member: Member, remote: str) -> None:
    """A repo no team was given is open to everyone; otherwise the member must be in one of its teams."""
    holders = {name for (name,) in await (await conn.execute(_HOLDERS, {"remote": remote})).fetchall()}
    if holders and holders.isdisjoint(member.teams):
        raise NoAccess(sorted(holders))


async def id_of(conn: AsyncConnection, name: str) -> UUID:
    return await _id(conn, "team", name)


async def _id(conn: AsyncConnection, kind: str, name: str) -> UUID:
    row = await (await conn.execute(f"select id from {kind}s where name = %s", (name,))).fetchone()
    if row is None:
        raise Unknown(f"{kind} {name}")
    return row[0]
