"""Notes from one member's agent to another member's agents, or to everyone working in a repo."""

from datetime import timedelta
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import class_row

from buddies.core.models import Member, Message, NoAccess, Unreachable
from buddies.store import limits, members, teams
from buddies.store.repos import WITH_REPO

# A message nobody read is offered this long, then ignored.
KEPT = timedelta(days=7)
# A member is one person with any number of agent sessions, and the server
# cannot tell them apart. A message stays in reach this long after the first
# of them read it, so that the sessions working beside it get it too.
LINGER = timedelta(hours=1)

_SEND = (
    WITH_REPO
    + """
insert into messages (repo_id, sender_id, recipient_id, text)
select id, %(sender_id)s, %(recipient_id)s, %(text)s from repo
"""
)

# What others sent to the reader or to everyone in the repo, newest first.
_INCOMING = """
select g.id, m.name as sender, g.recipient_id is null as everyone, g.text,
       floor(extract(epoch from now() - g.created_at) / 60)::int as minutes,
       r.at is not null as read
from messages g
join members m on m.id = g.sender_id
join repos p on p.id = g.repo_id
left join reads r on r.message_id = g.id and r.member_id = %(reader_id)s
where p.remote = %(remote)s
  and g.sender_id <> %(reader_id)s
  and (g.recipient_id = %(reader_id)s or g.recipient_id is null)
  and m.blocked_at is null
  and g.created_at > now() - %(kept)s
  and (r.at is null or r.at > now() - %(linger)s)
order by g.created_at desc, g.id desc
limit 20
"""

_READ = """
insert into reads (message_id, member_id)
select unnest(%(ids)s::uuid[]), %(reader_id)s
on conflict do nothing
"""


async def send(conn: AsyncConnection, sender: Member, remote: str, text: str, to: str | None) -> None:
    """Leave a message for one member's agents, or without `to` for everyone working in the repo."""
    await teams.check(conn, sender, remote)
    recipient = await _reader(conn, sender, remote, to) if to else None
    await limits.check(conn, sender, "messages")
    await conn.execute(_SEND, {"remote": remote, "sender_id": sender.id, "recipient_id": recipient, "text": text})


async def waiting(conn: AsyncConnection, reader: Member, remote: str, *, read: bool = False) -> list[Message]:
    """The messages the reader's agents have yet to read. With `read`, they are being read now."""
    found = await _incoming(conn, reader, remote, LINGER)
    if read:
        await mark_read(conn, reader, [message.id for message in found])
    return found


async def mark_read(conn: AsyncConnection, reader: Member, ids: list[UUID]) -> None:
    """Record that one of the reader's agents received these messages."""
    if ids:
        await conn.execute(_READ, {"ids": ids, "reader_id": reader.id})


async def recent(conn: AsyncConnection, reader: Member, remote: str) -> list[Message]:
    """Every message of the last days, read or not, for a person to look through."""
    return await _incoming(conn, reader, remote, KEPT)


async def _incoming(conn: AsyncConnection, reader: Member, remote: str, linger: timedelta) -> list[Message]:
    await teams.check(conn, reader, remote)
    async with conn.cursor(row_factory=class_row(Message)) as cur:
        await cur.execute(_INCOMING, {"remote": remote, "reader_id": reader.id, "kept": KEPT, "linger": linger})
        return await cur.fetchall()


async def _reader(conn: AsyncConnection, sender: Member, remote: str, name: str) -> UUID:
    """The member a message is for: somebody else, who can read the repo."""
    member = await members.by_name(conn, name)
    if member is None or member.id == sender.id:
        raise Unreachable(name)
    try:
        await teams.check(conn, member, remote)
    except NoAccess:
        raise Unreachable(name) from None
    return member.id
