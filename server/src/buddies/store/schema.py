from importlib.resources import files

from psycopg import AsyncConnection

MIGRATIONS = files(__package__) / "migrations"


async def migrate(conn: AsyncConnection) -> list[str]:
    """Apply pending migrations in one transaction. Safe to run from several servers at once."""
    async with conn.transaction():
        await conn.execute("select pg_advisory_xact_lock(hashtext('buddies.migrate'))")
        await conn.execute(
            "create table if not exists migrations"
            " (name text primary key, applied_at timestamptz not null default now())"
        )
        applied = {name for (name,) in await (await conn.execute("select name from migrations")).fetchall()}
        pending = sorted(
            f.name for f in MIGRATIONS.iterdir() if f.name.endswith(".sql") and f.name not in applied
        )
        for name in pending:
            await conn.execute((MIGRATIONS / name).read_text())
            await conn.execute("insert into migrations (name) values (%s)", (name,))
        return pending
