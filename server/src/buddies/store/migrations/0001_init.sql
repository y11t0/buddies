create table members (
    id uuid primary key default uuidv7(),
    name text not null unique,
    scopes text[] not null,
    -- The address the company's sign-in knows the member by, in lower case.
    -- A member without one can only use their token.
    email text unique check (email = lower(email)),
    created_at timestamptz not null default now(),
    -- Set to stop a member whose agent or token went wrong: their tokens are
    -- refused and nothing they wrote is served until it is cleared.
    blocked_at timestamptz
);

-- A member has the token that was printed when they were added, and one more
-- for each time they signed in through the identity provider: one for each
-- machine or agent. Only a token's digest is kept.
create table tokens (
    hash bytea primary key,
    member_id uuid not null references members,
    created_at timestamptz not null default now()
);

create table repos (
    id uuid primary key default uuidv7(),
    remote text not null unique,
    created_at timestamptz not null default now()
);

-- "everyone" is how a lesson for all members is addressed, so no team may take the name.
create table teams (
    id uuid primary key default uuidv7(),
    name text not null unique check (name <> 'everyone'),
    created_at timestamptz not null default now()
);

create table team_members (
    team_id uuid not null references teams,
    member_id uuid not null references members,
    primary key (team_id, member_id)
);

-- A repo that no team was given is open to every member. Once a team is given
-- it, only the teams it was given to can use its memory. `repo` is a
-- normalized remote, or an owner ending in "/" that covers every repo below it.
create table team_repos (
    team_id uuid not null references teams,
    repo text not null,
    primary key (team_id, repo)
);

-- Lessons are append-only. A lesson is about one repo, or holds across one
-- team's work, or with neither set holds for everyone; `scope_id` names that
-- one place. A lesson is replaced by a newer row pointing at it, and the
-- composite foreign key keeps the replacement in the same place. `cites` holds
-- the lines of code a lesson depends on, as its author copied them: each
-- reader's client looks for them in the reader's own checkout. `triggers`
-- holds text that brings a lesson to an agent whose command, or what the
-- command printed, has it: that too is looked for on the reader's machine.
create table records (
    id uuid primary key default uuidv7(),
    repo_id uuid references repos,
    team_id uuid references teams,
    author_id uuid not null references members,
    kind text not null,
    summary text not null,
    detail text not null,
    paths text[] not null,
    evidence text,
    cites jsonb not null default '[]',
    triggers text[] not null default '{}',
    supersedes_id uuid,
    created_at timestamptz not null default now(),
    search tsvector not null,
    scope_id uuid generated always as
        (coalesce(repo_id, team_id, '00000000-0000-0000-0000-000000000000')) stored,
    check (repo_id is null or team_id is null),
    unique (scope_id, id),
    foreign key (scope_id, supersedes_id) references records (scope_id, id)
);

create index records_search on records using gin (search);
create index records_replacing on records (supersedes_id);

create function forbid_change() returns trigger language plpgsql as $$
begin
    raise exception '% is append-only', tg_table_name;
end $$;

create trigger records_append_only before update or delete on records
    for each row execute function forbid_change();

-- A lesson is its author's word alone until another member confirms it. Only
-- then is it given to other agents unasked, and only then does it hide the
-- lesson it replaces: one agent gone wrong cannot speak to the others alone.
-- Confirming again moves `at` forward, which keeps the lesson from expiring.
create table confirmations (
    record_id uuid not null references records,
    member_id uuid not null references members,
    at timestamptz not null default now(),
    primary key (record_id, member_id)
);

-- Whoever runs the server can take a lesson out of circulation without deleting it.
create table withdrawals (
    record_id uuid primary key references records,
    at timestamptz not null default now()
);

-- The lessons that count: not withdrawn, and written by a member who is not
-- blocked. `confirmed_by` names the members, not blocked either, who confirmed
-- each, and `vouched_at` is when a member last stood behind it: its author by
-- writing it, or another member by confirming it.
create view live_records as
select r.*,
       array(select by.name from confirmations c join members by on by.id = c.member_id
             where c.record_id = r.id and by.blocked_at is null
             order by c.at) as confirmed_by,
       greatest(r.created_at,
                (select max(c.at) from confirmations c join members by on by.id = c.member_id
                 where c.record_id = r.id and by.blocked_at is null)) as vouched_at
from records r
join members m on m.id = r.author_id
where m.blocked_at is null
  and not exists (select from withdrawals w where w.record_id = r.id);

-- What members' agents are doing right now, in two tables. Both are advisory
-- and short-lived: a row counts for a few hours after it was written, and
-- nothing is ever refused because of one.

-- What an agent said it is about to work on.
create table claims (
    id uuid primary key default uuidv7(),
    repo_id uuid not null references repos,
    member_id uuid not null references members,
    summary text not null,
    paths text[] not null,
    created_at timestamptz not null default now()
);

create index claims_recent on claims (repo_id, created_at);

-- The files an agent changed, as its hooks reported them: one row per member,
-- branch and file, moved forward each time the file is edited again.
create table edits (
    id uuid primary key default uuidv7(),
    repo_id uuid not null references repos,
    member_id uuid not null references members,
    branch text not null,
    path text not null,
    at timestamptz not null default now(),
    unique (repo_id, member_id, branch, path)
);

create index edits_recent on edits (repo_id, at);

-- A note from one member's agent to another member's agents, or with no
-- recipient to everyone working in the repo. A message is its sender's word
-- alone and nobody confirms it, so no agent is ever given one unasked: a hook
-- says only that one is waiting and from whom, and the agent reads it itself.
create table messages (
    id uuid primary key default uuidv7(),
    repo_id uuid not null references repos,
    sender_id uuid not null references members,
    recipient_id uuid references members,
    text text not null,
    created_at timestamptz not null default now()
);

create index messages_recent on messages (repo_id, created_at);

-- When a member's agents first read a message.
create table reads (
    message_id uuid not null references messages,
    member_id uuid not null references members,
    at timestamptz not null default now(),
    primary key (message_id, member_id)
);
