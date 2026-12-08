"""What members' agents are doing in a repo right now: the work they claimed and the files they are changing."""

from datetime import timedelta
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import class_row

from buddies.core.models import Member, Work
from buddies.core.paths import covers
from buddies.store import limits, teams

# Work is shown this long after it was said or last seen, then ignored. Agents
# cannot be trusted to say when they are done, so nothing has to be released.
LIVE = timedelta(hours=4)

_REPO = """
with repo as (
    insert into repos (remote) values (%(remote)s)
    on conflict (remote) do update set remote = excluded.remote
    returning id
)
"""

_CLAIM = (
    _REPO
    + """
insert into claims (repo_id, member_id, summary, paths)
select id, %(member_id)s, %(summary)s, %(paths)s from repo
"""
)

_EDITED = (
    _REPO
    + """
insert into edits (repo_id, member_id, branch, path)
select repo.id, %(member_id)s, %(branch)s, file.path
from repo, (select distinct unnest(%(files)s::text[]) as path) file
on conflict (repo_id, member_id, branch, path) do update set at = now()
"""
)

# Claims and edits in one shape, newest first. An edit is one file on one branch.
_LIVE = """
select w.id, m.name as member, m.id = %(reader_id)s as yours, w.summary, w.paths, w.branch,
       floor(extract(epoch from now() - w.at) / 60)::int as minutes
from (
    select id, repo_id, member_id, summary, paths, null as branch, created_at as at from claims
    union all
    select id, repo_id, member_id, null, array[path], branch, at from edits
) w
join members m on m.id = w.member_id
join repos p on p.id = w.repo_id
where p.remote = %(remote)s and w.at > now() - %(live)s and m.blocked_at is null
order by w.at desc, w.id desc
"""


async def claim(conn: AsyncConnection, member: Member, remote: str, summary: str, paths: list[str]) -> None:
    """Say what a member's agent is about to work on in the repo."""
    await teams.check(conn, member, remote)
    await limits.check(conn, member, "claims")
    await conn.execute(_CLAIM, {"remote": remote, "member_id": member.id, "summary": summary, "paths": paths})


async def edited(conn: AsyncConnection, member: Member, remote: str, branch: str, files: list[str]) -> None:
    """Note the files a member's agent is changing on a branch. Hooks repeat it on every edit."""
    await teams.check(conn, member, remote)
    await conn.execute(_EDITED, {"remote": remote, "member_id": member.id, "branch": branch, "files": files})


async def everyone(conn: AsyncConnection, reader: Member, remote: str) -> list[Work]:
    """All live work in the repo: each claim, and per member and branch the files changed there."""
    merged: dict[object, Work] = {}
    for work in await _live(conn, reader, remote):
        key = work.id if work.summary else (work.member, work.branch)
        if key in merged:
            merged[key].paths += work.paths
        else:
            merged[key] = work
    return list(merged.values())


async def near(
    conn: AsyncConnection, reader: Member, remote: str, branch: str, files: list[str], seen: list[UUID], limit: int
) -> list[Work]:
    """Live work that touches these files, as it may be put in front of the reader's agent unasked.

    What a member said they are doing is their word alone, so only the fact
    that they said it is passed on, about the reader's own files: `summary` is
    empty and `paths` are the files asked about. The reader's own work counts
    only as files changed on another branch, where a second checkout of theirs
    collides with this one like anybody else's.
    """
    found = []
    for work in await _live(conn, reader, remote):
        if work.id in seen or (work.yours and (work.summary or work.branch == branch)):
            continue
        if work.summary is None:
            touched = [file for file in files if file == work.paths[0]]
        else:
            touched = [file for file in files if any(covers(entry, file) for entry in work.paths)]
        if touched:
            found.append(work.model_copy(update={"summary": None, "paths": touched}))
    return found[:limit]


async def _live(conn: AsyncConnection, reader: Member, remote: str) -> list[Work]:
    await teams.check(conn, reader, remote)
    async with conn.cursor(row_factory=class_row(Work)) as cur:
        await cur.execute(_LIVE, {"remote": remote, "reader_id": reader.id, "live": LIVE})
        return await cur.fetchall()
