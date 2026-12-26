from datetime import timedelta
from typing import NamedTuple
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.errors import ForeignKeyViolation
from psycopg.rows import class_row, dict_row
from psycopg.types.json import Jsonb

from buddies.core.models import EVERYONE, CannotSupersede, Kind, Member, NewRecord, NotYourTeam, OwnLesson, Record, Unknown
from buddies.core.paths import covers, plain_entries
from buddies.core.search import searchable
from buddies.store import limits, teams
from buddies.store.vectors import Vector

# A lesson counts for this long after a member last stood behind it: its author
# by writing it, or another member by confirming it. After that it is neither
# found nor given until somebody confirms it again. Nothing is deleted.
LASTS = timedelta(days=90)
# Decisions from this recent window are also given at the start of a turn,
# before the agent opens the specific files they mention.
RECENT_DECISIONS = timedelta(days=7)

# The repo row is created on a repo's first lesson; a lesson for a team or for everyone has none.
_INSERT = """
with repo as (
    insert into repos (remote) select %(remote)s::text where %(remote)s::text is not null
    on conflict (remote) do update set remote = excluded.remote
    returning id
)
insert into records
    (repo_id, team_id, author_id, kind, summary, detail, paths, evidence, cites, triggers, supersedes_id, search)
values ((select id from repo), %(team_id)s, %(author_id)s, %(kind)s, %(summary)s, %(detail)s, %(paths)s,
        %(evidence)s, %(cites)s, %(triggers)s, %(supersedes)s, to_tsvector('english', %(text)s))
returning id, created_at
"""

_LESSONS = """
select r.id, r.kind, r.summary, r.detail, r.paths, r.evidence, r.cites, r.triggers, r.supersedes_id as supersedes,
       case when r.repo_id is null then coalesce(t.name, %(everyone)s) end as team,
       m.name as author, r.created_at, r.confirmed_by, p.remote
from live_records r
join members m on m.id = r.author_id
left join repos p on p.id = r.repo_id
left join teams t on t.id = r.team_id
"""

# A lesson is hidden once a replacement counts for the reader: one that another
# member confirmed, or one the reader wrote. A decision needs nobody's word to
# replace a decision, but a lesson about the code still takes a second member.
_CURRENT = """
not exists (
    select from live_records newer
    where newer.supersedes_id = r.id
      and (cardinality(newer.confirmed_by) > 0 or newer.author_id = %(reader_id)s
           or (newer.kind = 'decision' and r.kind = 'decision'))
)
"""

_FRESH = "r.vouched_at > now() - %(lasts)s"

# The repo's lessons together with those of the reader's teams and of everyone.
_IN_REACH = "(p.remote = %(remote)s or (r.repo_id is null and (r.team_id is null or t.name = any(%(teams)s))))"

# The query terms are OR-ed, so a lesson matching more of them ranks higher.
_SEARCH = f"""
{_LESSONS}
cross join (select replace(plainto_tsquery('english', %(query)s)::text, '&', '|')::tsquery as terms) q
where {_IN_REACH}
  and r.search @@ q.terms
  and {_FRESH}
  and {_CURRENT}
order by ts_rank(r.search, q.terms) desc, r.id desc
limit %(limit)s
"""

# On a server with an embedding model. The lessons that have every word of the
# query still come first, as they do for a query made of names from the code.
# The rest follow by how near their meaning is to the query's, which finds a
# lesson that says it in other words or in another language. A lesson the model
# has not placed yet is found by any of the words, after the others.
_SEARCH_BY_MEANING = f"""
{_LESSONS}
left join record_vectors v on v.record_id = r.id and v.model = %(model)s
cross join (select plainto_tsquery('english', %(query)s) as every_word,
                   replace(plainto_tsquery('english', %(query)s)::text, '&', '|')::tsquery as any_word) q
where {_IN_REACH}
  and (v.record_id is not null or r.search @@ q.any_word)
  and {_FRESH}
  and {_CURRENT}
order by r.search @@ q.every_word desc,
         case when r.search @@ q.every_word then ts_rank(r.search, q.every_word) end desc nulls last,
         v.vector <=> %(vector)s::vector,
         ts_rank(r.search, q.any_word) desc,
         r.id desc
limit %(limit)s
"""

# The repo's lessons that may be about some files, so that only those are compared
# with the files one by one: a lesson whose paths have one of the plain entries
# that cover them, or an entry that has to be worked out, which is a glob or a
# path with a "//" or a "." step in it.
_NEAR = r"""
select id, paths from records
where scope_id = (select id from repos where remote = %(remote)s)
  and (paths && %(entries)s::text[] or array_to_string(paths, ' ') ~ '[*?[]|//|\./|/\.')
"""

_IN_REPO = f"{_LESSONS} where p.remote = %(remote)s and {_FRESH} and {_CURRENT} order by r.id desc"

_AMONG = f"{_LESSONS} where r.id = any(%(ids)s) and {_FRESH} and {_CURRENT} order by r.id desc"

# What a reader's agent may be given when a command of its has a lesson's trigger:
# as with files, confirmed lessons, the reader's own, and decisions.
_TRIGGERED = f"""
{_LESSONS}
where {_IN_REACH}
  and cardinality(r.triggers) > 0
  and (cardinality(r.confirmed_by) > 0 or r.author_id = %(reader_id)s or r.kind = 'decision')
  and {_FRESH}
  and {_CURRENT}
order by r.id desc
"""

_DECISIONS = f"""
{_LESSONS}
where {_IN_REACH}
  and r.kind = 'decision'
  and r.created_at > now() - %(lately)s
  and {_FRESH}
  and {_CURRENT}
order by r.id desc
limit %(limit)s
"""

_TURN_DECISIONS = f"""
{_LESSONS}
where {_IN_REACH}
  and r.kind = 'decision'
  and (r.created_at > now() - %(lately)s or cardinality(r.paths) = 0)
  and {_FRESH}
  and {_CURRENT}
order by r.id desc
limit %(limit)s
"""

_ONE = f"{_LESSONS} where r.id = %(id)s"

_EVERY = """
select r.id, r.created_at, m.name as author, coalesce(p.remote, t.name, %(everyone)s) as place, r.summary,
       m.blocked_at is not null as blocked,
       exists (select from withdrawals w where w.record_id = r.id) as withdrawn,
       array(select by.name from confirmations c join members by on by.id = c.member_id
             where c.record_id = r.id order by c.at) as confirmed_by,
       greatest(r.created_at,
                (select max(c.at) from confirmations c join members by on by.id = c.member_id
                 where c.record_id = r.id and by.blocked_at is null)) <= now() - %(lasts)s as expired,
       (select count(*) from deliveries d where d.record_id = r.id) as given
from records r
join members m on m.id = r.author_id
left join repos p on p.id = r.repo_id
left join teams t on t.id = r.team_id
where %(author)s::text is null or m.name = %(author)s
order by r.id desc
limit %(limit)s
"""


# What became of the lessons written lately. Each is counted under one state, so they add up.
_COUNTS = """
select count(*) as written,
       count(distinct r.author_id) as authors,
       count(*) filter (where l.id is null) as withdrawn,
       count(*) filter (where l.id is not null and replaced) as corrected,
       count(*) filter (where cardinality(l.confirmed_by) > 0 and not replaced) as confirmed,
       count(*) filter (where cardinality(l.confirmed_by) = 0 and not replaced) as unconfirmed
from records r
left join live_records l on l.id = r.id
cross join lateral (
    select exists (select from live_records newer
                   where newer.supersedes_id = r.id and cardinality(newer.confirmed_by) > 0) as replaced
) c
where r.created_at > now() - %(lately)s
"""

_GIVEN = """
select count(*) as given, count(distinct record_id) as lessons, count(distinct member_id) as readers
from deliveries
where day > current_date - %(lately)s
"""


class About(NamedTuple):
    """The current lessons about some files, as one reader may have them."""

    given: list[Record]
    """Confirmed by another member, or the reader's own: these may be put in front of the reader's agent unasked."""
    waiting: list[Record]
    """Somebody else's word alone so far: the reader's agent sees these only by asking."""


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

    cited = [f"{cite.path} {cite.text}" for cite in new.cites]
    text = searchable(" ".join([new.summary, new.detail, *new.paths, *cited, *new.triggers]))
    fields = new.model_dump()
    params = fields | place | {"author_id": author.id, "text": text, "cites": Jsonb(fields["cites"])}
    try:
        async with conn.transaction():
            row = await (await conn.execute(_INSERT, params)).fetchone()
    except ForeignKeyViolation as error:
        raise CannotSupersede(new.supersedes) from error
    return Record(**new.model_dump(), id=row[0], author=author.name, created_at=row[1], team=team)


async def search(
    conn: AsyncConnection, reader: Member, remote: str, query: str, limit: int, near: Vector | None = None
) -> list[Record]:
    """The lessons in the reader's reach that fit the query best: by its words, and with `near`, by its meaning too."""
    await teams.check(conn, reader, remote)
    params = _reader(reader) | {"remote": remote, "teams": reader.teams, "query": searchable(query), "limit": limit}
    async with conn.cursor(row_factory=class_row(Record)) as cur:
        if near is None:
            await cur.execute(_SEARCH, params)
        else:
            await cur.execute(_SEARCH_BY_MEANING, params | {"model": near.model, "vector": str(near)})
        return await cur.fetchall()


async def about(conn: AsyncConnection, reader: Member, remote: str, files: list[str] | None) -> About:
    """The repo's current lessons whose `paths` cover one of these files, newest first; all of them without `files`."""
    await teams.check(conn, reader, remote)
    async with conn.cursor(row_factory=class_row(Record)) as cur:
        if files is None:
            await cur.execute(_IN_REPO, _reader(reader) | {"remote": remote})
        else:
            await cur.execute(_AMONG, _reader(reader) | {"ids": await _covering(conn, remote, files)})
        found = await cur.fetchall()
    direct = [
        bool(record.confirmed_by) or record.author == reader.name or record.kind == Kind.DECISION
        for record in found
    ]
    return About(
        given=[record for record, ok in zip(found, direct) if ok],
        waiting=[record for record, ok in zip(found, direct) if not ok],
    )


async def decisions(
    conn: AsyncConnection, reader: Member, remote: str, days: int = 14, limit: int = 50
) -> list[Record]:
    """Active decisions in the reader's reach recorded within the last `days` days, newest first."""
    await teams.check(conn, reader, remote)
    params = _reader(reader) | {
        "remote": remote,
        "teams": reader.teams,
        "lately": timedelta(days=days),
        "limit": limit,
    }
    async with conn.cursor(row_factory=class_row(Record)) as cur:
        await cur.execute(_DECISIONS, params)
        return await cur.fetchall()


async def turn_decisions(conn: AsyncConnection, reader: Member, remote: str, limit: int = 20) -> list[Record]:
    """Recent or repo-wide decisions to surface at the start of a turn, newest first."""
    await teams.check(conn, reader, remote)
    params = _reader(reader) | {
        "remote": remote,
        "teams": reader.teams,
        "lately": RECENT_DECISIONS,
        "limit": limit,
    }
    async with conn.cursor(row_factory=class_row(Record)) as cur:
        await cur.execute(_TURN_DECISIONS, params)
        return await cur.fetchall()


async def _covering(conn: AsyncConnection, remote: str, files: list[str]) -> list[UUID]:
    """The repo's lessons whose `paths` cover one of these files, whether or not they still count."""
    entries = list(set().union(*map(plain_entries, files)))
    near = await conn.execute(_NEAR, {"remote": remote, "entries": entries})
    return [id async for id, paths in near if any(covers(entry, file) for entry in paths for file in files)]


async def triggered(conn: AsyncConnection, reader: Member, remote: str) -> list[Record]:
    """The lessons with triggers that the reader's agent may be given in this repo, newest first."""
    await teams.check(conn, reader, remote)
    async with conn.cursor(row_factory=class_row(Record)) as cur:
        await cur.execute(_TRIGGERED, _reader(reader) | {"remote": remote, "teams": reader.teams})
        return await cur.fetchall()


async def confirm(conn: AsyncConnection, member: Member, record_id: UUID) -> Record:
    """Add a member's word to a lesson somebody else wrote, after which it is given to everyone's agents.

    Confirming a lesson again, expired or not, makes it count from now.
    """
    async with conn.cursor(row_factory=dict_row) as cur:
        row = await (await cur.execute(_ONE, _reader(member) | {"id": record_id})).fetchone()
    if row is None:
        raise Unknown(f"lesson {record_id}")
    record = Record(**row)
    if row["remote"] is not None:
        await teams.check(conn, member, row["remote"])
    elif record.team not in (EVERYONE, *member.teams):
        raise NotYourTeam(record.team)
    if record.author == member.name:
        raise OwnLesson
    await limits.check(conn, member, "confirmations")
    await conn.execute(
        "insert into confirmations (record_id, member_id) values (%s, %s)"
        " on conflict (record_id, member_id) do update set at = now()",
        (record_id, member.id),
    )
    if member.name not in record.confirmed_by:
        record.confirmed_by.append(member.name)
    return record


async def note_given(conn: AsyncConnection, reader: Member, ids: list[UUID]) -> None:
    """Count these lessons as given to the reader's agents today; ids of anything else are passed over."""
    await conn.execute(
        "insert into deliveries (record_id, member_id)"
        " select id, %(reader_id)s from records where id = any(%(ids)s) and author_id <> %(reader_id)s"
        " on conflict do nothing",
        {"reader_id": reader.id, "ids": ids},
    )


async def withdraw(conn: AsyncConnection, record_id: UUID) -> None:
    """Take a lesson out of circulation. If it replaced another, that one counts again."""
    try:
        async with conn.transaction():
            await conn.execute("insert into withdrawals (record_id) values (%s) on conflict do nothing", (record_id,))
    except ForeignKeyViolation as error:
        raise Unknown(f"lesson {record_id}") from error


async def restore(conn: AsyncConnection, record_id: UUID) -> None:
    await conn.execute("delete from withdrawals where record_id = %s", (record_id,))


async def every(conn: AsyncConnection, author: str | None, limit: int | None) -> list[dict]:
    """The newest lessons with what became of each: withdrawn and expired ones and those of blocked members too."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(_EVERY, {"author": author, "limit": limit, "everyone": EVERYONE, "lasts": LASTS})
        return await cur.fetchall()


async def counts(conn: AsyncConnection, days: int) -> dict:
    """How many lessons were written in the last days and what became of them, and how often lessons were given."""
    async with conn.cursor(row_factory=dict_row) as cur:
        written = await (await cur.execute(_COUNTS, {"lately": timedelta(days=days)})).fetchone()
        given = await (await cur.execute(_GIVEN, {"lately": days})).fetchone()
    return written | given


def _reader(reader: Member) -> dict:
    return {"reader_id": reader.id, "everyone": EVERYONE, "lasts": LASTS}
