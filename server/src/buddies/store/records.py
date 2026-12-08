from psycopg import AsyncConnection
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.rows import class_row

from buddies.core.models import CannotSupersede, Member, NewRecord, Record
from buddies.core.search import searchable
from buddies.store import teams

_INSERT = """
with repo as (
    insert into repos (remote) values (%(remote)s)
    on conflict (remote) do update set remote = excluded.remote
    returning id
)
insert into records (repo_id, author_id, kind, summary, detail, paths, evidence, supersedes_id, search)
select repo.id, %(author_id)s, %(kind)s, %(summary)s, %(detail)s, %(paths)s, %(evidence)s, %(supersedes)s,
       to_tsvector('english', %(text)s)
from repo
returning id, created_at
"""

# Only current lessons are returned: a row that another row points at is hidden.
# The query terms are OR-ed, so a lesson matching more of them ranks higher.
_SEARCH = """
select r.id, r.kind, r.summary, r.detail, r.paths, r.evidence,
       r.supersedes_id as supersedes, m.name as author, r.created_at
from records r
join repos p on p.id = r.repo_id
join members m on m.id = r.author_id
cross join (select replace(plainto_tsquery('english', %(query)s)::text, '&', '|')::tsquery as terms) q
where p.remote = %(remote)s
  and r.search @@ q.terms
  and not exists (select from records newer where newer.supersedes_id = r.id)
order by ts_rank(r.search, q.terms) desc, r.id desc
limit %(limit)s
"""


async def remember(conn: AsyncConnection, author: Member, remote: str, new: NewRecord) -> Record:
    await teams.check(conn, author, remote)
    text = searchable(" ".join([new.summary, new.detail, *new.paths]))
    params = new.model_dump() | {"remote": remote, "author_id": author.id, "text": text}
    try:
        async with conn.transaction():
            row = await (await conn.execute(_INSERT, params)).fetchone()
    except (ForeignKeyViolation, UniqueViolation) as error:
        raise CannotSupersede(new.supersedes) from error
    return Record(**new.model_dump(), id=row[0], author=author.name, created_at=row[1])


async def search(conn: AsyncConnection, reader: Member, remote: str, query: str, limit: int) -> list[Record]:
    await teams.check(conn, reader, remote)
    async with conn.cursor(row_factory=class_row(Record)) as cur:
        await cur.execute(_SEARCH, {"remote": remote, "query": searchable(query), "limit": limit})
        return await cur.fetchall()
