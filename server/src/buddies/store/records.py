from uuid import UUID

from psycopg import AsyncConnection
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.rows import class_row

from buddies.core.models import EVERYONE, CannotSupersede, Member, NewRecord, NotYourTeam, Record
from buddies.core.paths import covers
from buddies.core.search import searchable
from buddies.store import limits, teams

# The repo row is created on a repo's first lesson; a lesson for a team or for everyone has none.
_INSERT = """
with repo as (
    insert into repos (remote) select %(remote)s::text where %(remote)s::text is not null
    on conflict (remote) do update set remote = excluded.remote
    returning id
)
insert into records (repo_id, team_id, author_id, kind, summary, detail, paths, evidence, supersedes_id, search)
values ((select id from repo), %(team_id)s, %(author_id)s, %(kind)s, %(summary)s, %(detail)s, %(paths)s,
        %(evidence)s, %(supersedes)s, to_tsvector('english', %(text)s))
returning id, created_at
"""

_LESSONS = """
select r.id, r.kind, r.summary, r.detail, r.paths, r.evidence, r.supersedes_id as supersedes,
       case when r.repo_id is null then coalesce(t.name, %(everyone)s) end as team,
       m.name as author, r.created_at
from records r
join members m on m.id = r.author_id
left join repos p on p.id = r.repo_id
left join teams t on t.id = r.team_id
"""

# A reader gets the repo's lessons together with those of their teams and of everyone.
# Only current lessons are returned: a row that another row points at is hidden.
# The query terms are OR-ed, so a lesson matching more of them ranks higher.
_SEARCH = (
    _LESSONS
    + """
cross join (select replace(plainto_tsquery('english', %(query)s)::text, '&', '|')::tsquery as terms) q
where (p.remote = %(remote)s or (r.repo_id is null and (r.team_id is null or t.name = any(%(teams)s))))
  and r.search @@ q.terms
  and not exists (select from records newer where newer.supersedes_id = r.id)
order by ts_rank(r.search, q.terms) desc, r.id desc
limit %(limit)s
"""
)

# The repo's current lessons that name files, newest first; which files they cover is decided in Python.
_ANCHORED = (
    _LESSONS
    + """
where p.remote = %(remote)s
  and cardinality(r.paths) > 0
  and r.id <> all(%(seen)s::uuid[])
  and not exists (select from records newer where newer.supersedes_id = r.id)
order by r.id desc
"""
)


async def remember(
    conn: AsyncConnection, author: Member, remote: str, new: NewRecord, team: str | None = None
) -> Record:
    """Store a lesson about the repo, or with `team` set, one that holds for that team or for everyone."""
    if team is None:
        await teams.check(conn, author, remote)
        place = {"remote": remote, "team_id": None}
    elif team == EVERYONE:
        place = {"remote": None, "team_id": None}
    elif team in author.teams:
        place = {"remote": None, "team_id": await teams.id_of(conn, team)}
    else:
        raise NotYourTeam(team)
    await limits.check(conn, author, "records")

    text = searchable(" ".join([new.summary, new.detail, *new.paths]))
    params = new.model_dump() | place | {"author_id": author.id, "text": text}
    try:
        async with conn.transaction():
            row = await (await conn.execute(_INSERT, params)).fetchone()
    except (ForeignKeyViolation, UniqueViolation) as error:
        raise CannotSupersede(new.supersedes) from error
    return Record(**new.model_dump(), id=row[0], author=author.name, created_at=row[1], team=team)


async def search(conn: AsyncConnection, reader: Member, remote: str, query: str, limit: int) -> list[Record]:
    await teams.check(conn, reader, remote)
    params = {"remote": remote, "teams": reader.teams, "everyone": EVERYONE, "query": searchable(query), "limit": limit}
    async with conn.cursor(row_factory=class_row(Record)) as cur:
        await cur.execute(_SEARCH, params)
        return await cur.fetchall()


async def anchored(
    conn: AsyncConnection, reader: Member, remote: str, files: list[str], seen: list[UUID], limit: int
) -> list[Record]:
    """Lessons whose `paths` cover one of these files, leaving out the ones the reader's session already got."""
    await teams.check(conn, reader, remote)
    async with conn.cursor(row_factory=class_row(Record)) as cur:
        await cur.execute(_ANCHORED, {"remote": remote, "seen": seen, "everyone": EVERYONE})
        found = [
            record async for record in cur if any(covers(entry, file) for entry in record.paths for file in files)
        ]
    return found[:limit]
