create table members (
    id uuid primary key default uuidv7(),
    name text not null unique,
    token_hash bytea not null unique,
    scopes text[] not null,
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
-- one place. A lesson is replaced by a newer row pointing at it: the unique
-- constraint lets exactly one row replace it, and the composite foreign key
-- keeps the replacement in the same place.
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
    supersedes_id uuid unique,
    created_at timestamptz not null default now(),
    search tsvector not null,
    scope_id uuid generated always as
        (coalesce(repo_id, team_id, '00000000-0000-0000-0000-000000000000')) stored,
    check (repo_id is null or team_id is null),
    unique (scope_id, id),
    foreign key (scope_id, supersedes_id) references records (scope_id, id)
);

create index records_search on records using gin (search);

create function forbid_change() returns trigger language plpgsql as $$
begin
    raise exception '% is append-only', tg_table_name;
end $$;

create trigger records_append_only before update or delete on records
    for each row execute function forbid_change();
