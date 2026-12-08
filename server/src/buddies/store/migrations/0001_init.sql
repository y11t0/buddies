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

-- Lessons are append-only. A lesson is replaced by a newer row pointing at it;
-- the unique constraint lets exactly one row replace it, and the composite
-- foreign key keeps the replacement inside the same repo.
create table records (
    id uuid primary key default uuidv7(),
    repo_id uuid not null references repos,
    author_id uuid not null references members,
    kind text not null,
    summary text not null,
    detail text not null,
    paths text[] not null,
    evidence text,
    supersedes_id uuid unique,
    created_at timestamptz not null default now(),
    search tsvector not null,
    unique (repo_id, id),
    foreign key (repo_id, supersedes_id) references records (repo_id, id)
);

create index records_search on records using gin (search);

create function forbid_change() returns trigger language plpgsql as $$
begin
    raise exception '% is append-only', tg_table_name;
end $$;

create trigger records_append_only before update or delete on records
    for each row execute function forbid_change();
