import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import httpx2
from cyclopts import App, Parameter, validators
from psycopg import AsyncConnection, OperationalError
from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import FeatureNotSupported, InsufficientPrivilege, UniqueViolation
from pydantic import ValidationError
from rich.console import Console
from rich.markup import escape
from rich.padding import Padding
from rich.table import Table

from buddies import __version__
from buddies.app import create_app
from buddies.banner import banner
from buddies.config import Settings
from buddies.core.identity import normalize_grant
from buddies.core.models import EVERYONE, READ, WRITE, Unknown
from buddies.store import members, records, teams, vectors
from buddies.store.schema import migrate

app = App(
    name="buddies-server",
    help="Shared memory and coordination server for a team's coding agents.",
    version=__version__,
)
member = App(name="member", help="Manage the people whose agents may connect.")
team = App(name="team", help="Group members into teams and give repos to them.")
lesson = App(name="lesson", help="Look over what agents recorded and take lessons out of circulation.")
app.command(member)
app.command(team)
app.command(lesson)

console = Console(highlight=False)


def main() -> None:
    app()


@app.default
def overview() -> None:
    console.print(banner("server"))
    app.help_print([])


@app.command
def serve() -> None:
    """Apply pending migrations and start the server."""
    settings = _settings()
    applied, people = asyncio.run(_prepare(settings))
    try:
        server = create_app(settings)
    except httpx2.HTTPError as error:
        _fail(f"BUDDIES_OIDC_ISSUER [bold]{settings.oidc_issuer}[/] does not say how to sign in\n    {error}")

    console.print(banner("server"))
    facts = Table.grid(padding=(0, 3))
    facts.add_row("[dim]mcp", f"http://{settings.host}:{settings.port}/mcp")
    facts.add_row("[dim]database", _describe(settings.database_url))
    facts.add_row("[dim]schema", f"applied {', '.join(applied)}" if applied else "up to date")
    facts.add_row("[dim]repos", ", ".join(settings.repos) or "every repo; [bold]BUDDIES_REPOS[/] limits it")
    facts.add_row("[dim]members", str(people) if people else "none yet, run [bold]buddies-server member add NAME")
    if settings.oidc_issuer:
        facts.add_row("[dim]sign-in", f"{settings.oidc_issuer} [dim]coming back to[/] {settings.url}/auth/callback")
    if settings.embeddings_model:
        model = f"{settings.embeddings_model} [dim]at[/] {settings.embeddings_url}"
        facts.add_row("[dim]search", f"by words and by meaning, {model}")
    console.print(Padding(facts, (0, 2, 1, 2), expand=False))

    server.run(transport="http", host=settings.host, port=settings.port, stateless_http=True, show_banner=False)


@member.command(name="add")
def member_add(name: str, *, email: str | None = None, team: tuple[str, ...] = (), read_only: bool = False) -> None:
    """Create a member and print their token.

    Parameters
    ----------
    name
        Who the token belongs to. Shown as the author of the lessons their agents record.
    email
        The address they sign in with, where the server is set up for your company's sign-in.
    team
        A team to put them in. Repeat it for several.
    read_only
        Issue a token that can search but not record.
    """
    email = email and _address(email)

    async def create(conn: AsyncConnection) -> str:
        token = await members.add(conn, name, [READ] if read_only else [READ, WRITE], email)
        for each in team:
            await teams.join(conn, each, name)
        return token

    token = _run(create, taken="a member with that name or address already exists")
    _done(f"member [bold]{name}[/] created")
    _show(token)


@member.command(name="list")
def member_list() -> None:
    """Show every member, their teams and what their token may do."""
    table = _table("name", "signs in as", "teams", "access")
    for person in _run(members.all):
        access = "[red]blocked" if person.blocked else "read, write" if WRITE in person.scopes else "read"
        table.add_row(person.name, person.email or "", ", ".join(person.teams), access)
    console.print(Padding(table if table.row_count else "[dim]no members yet", (1, 2), expand=False))


@member.command(name="email")
def member_email(name: str, address: str) -> None:
    """Say which address a member signs in with.

    Where the server is set up for your company's sign-in, a person who signs
    in is the member with their address. Nobody else gets in.
    """
    address = _address(address)
    _run(lambda conn: members.set_email(conn, name, address), taken="that address belongs to another member")
    _done(f"[bold]{name}[/] signs in as [bold]{address}[/]")


@member.command(name="token")
def member_token(name: str) -> None:
    """Give a member a new token in place of every one they have.

    For a lost machine or a token that got out. The old ones are refused at
    once, whether `member add` printed them or signing in gave them.
    """
    token = _run(lambda conn: members.reissue(conn, name))
    _done(f"[bold]{name}[/] has a new token and no other")
    _show(token)


@member.command
def block(name: str) -> None:
    """Stop a member whose agent or token went wrong.

    Their tokens are refused at once, and nothing they wrote is served: lessons,
    confirmations, claimed work. Lessons theirs had replaced count again.
    Nothing is deleted; `member unblock` brings it all back.
    """
    _run(lambda conn: members.block(conn, name))
    _done(f"[bold]{name}[/] is blocked")
    console.print(f"  [dim]See what they wrote with[/] buddies-server lesson list --by {name}\n")


@member.command
def unblock(name: str) -> None:
    """Let a blocked member back in, with everything they wrote."""
    _run(lambda conn: members.unblock(conn, name))
    _done(f"[bold]{name}[/] is no longer blocked")


@lesson.command(name="list")
def lesson_list(*, by: str | None = None, limit: int = 30) -> None:
    """Show the newest lessons and what became of each.

    An expired lesson is one nobody stood behind for 90 days. It is no longer
    found or given; a member who confirms it by id brings it back. How often a
    lesson was given to other members' agents is counted once a day for each.

    Parameters
    ----------
    by
        Only the lessons this member's agents wrote.
    limit
        How many to show.
    """
    found = _run(lambda conn: records.every(conn, by, limit))
    for row in found:
        if row["withdrawn"]:
            state = "[red]withdrawn"
        elif row["blocked"]:
            state = "[red]author blocked"
        elif row["expired"]:
            state = "[yellow]expired"
        elif row["confirmed_by"]:
            state = f"[green]confirmed by {', '.join(row['confirmed_by'])}"
        else:
            state = "[yellow]unconfirmed"
        console.print(f"\n  [bold]{row['id']}[/]  {state}")
        console.print(f"    {escape(row['summary'])}", soft_wrap=True)
        written = f"by {row['author']} on {row['created_at']:%Y-%m-%d %H:%M} · {escape(row['place'])}"
        console.print(f"    [dim]{written} · given {_many(row['given'], 'time')}")
    console.print("" if found else "\n  [dim]no lessons\n")


@lesson.command
def stats(*, days: Annotated[int, Parameter(validator=validators.Number(gte=1))] = 14) -> None:
    """Show whether lessons get written, confirmed and given.

    A lesson counts as given once a day for each member whose agents had it,
    other than its author. Whether it was of use to them is not known.

    Parameters
    ----------
    days
        How far back to look.
    """
    found = _run(lambda conn: records.counts(conn, days))
    table = _table(f"the last {days} days", "", "")
    table.add_row("written", str(found["written"]), f"[dim]by {_many(found['authors'], 'member')}")
    for state in ("confirmed", "unconfirmed", "corrected", "withdrawn"):
        table.add_row(f"  {state}", str(found[state]))
    table.add_row("given", str(found["given"]), f"[dim]{_many(found['lessons'], 'lesson')}, to {_many(found['readers'], 'member')}")
    console.print(Padding(table, (1, 2), expand=False))


@lesson.command
def withdraw(*ids: UUID, by: str | None = None) -> None:
    """Take lessons out of circulation without deleting them.

    A withdrawn lesson is no longer found or given to agents, and a lesson it
    had replaced counts again. `lesson restore` undoes it.

    Parameters
    ----------
    ids
        The lessons to withdraw.
    by
        Withdraw every lesson this member's agents wrote instead.
    """
    if bool(ids) == bool(by):
        _fail("give the ids of the lessons to withdraw, or [bold]--by NAME[/] for all of a member's")

    async def each(conn: AsyncConnection) -> int:
        chosen = ids or [row["id"] for row in await records.every(conn, by, limit=None) if not row["withdrawn"]]
        for id in chosen:
            await records.withdraw(conn, id)
        return len(chosen)

    _done(f"{_run(each)} withdrawn")


@lesson.command
def restore(*ids: UUID) -> None:
    """Put withdrawn lessons back."""

    if not ids:
        _fail("give the ids of the lessons to restore")

    async def each(conn: AsyncConnection) -> None:
        for id in ids:
            await records.restore(conn, id)

    _run(each)
    _done(f"{len(ids)} restored")


@team.command(name="add")
def team_add(name: str) -> None:
    """Create a team."""
    if name == EVERYONE:
        _fail(f"[bold]{EVERYONE}[/] already means all members; pick another name")
    _run(lambda conn: teams.add(conn, name), taken=f"a team named [bold]{name}[/] already exists")
    _done(f"team [bold]{name}[/] created")


@team.command(name="list")
def team_list() -> None:
    """Show every team with its members and the repos it was given."""
    table = _table("name", "members", "repos")
    for each in _run(teams.all):
        table.add_row(each.name, ", ".join(each.members), "\n".join(each.repos))
    console.print(Padding(table if table.row_count else "[dim]no teams yet", (1, 2), expand=False))


@team.command
def join(team: str, member: str) -> None:
    """Put a member in a team."""
    _run(lambda conn: teams.join(conn, team, member))
    _done(f"[bold]{member}[/] is in [bold]{team}[/]")


@team.command
def leave(team: str, member: str) -> None:
    """Take a member out of a team."""
    _run(lambda conn: teams.leave(conn, team, member))
    _done(f"[bold]{member}[/] is no longer in [bold]{team}[/]")


@team.command
def grant(team: str, repo: str) -> None:
    """Give a repo's memory to a team.

    A repo that no team was given is open to every member. Once it is given,
    only the teams it was given to can search and record its lessons.

    Parameters
    ----------
    team
        The team to give it to.
    repo
        A git remote, or an owner ending in `/` (github.com/acme/) for every repo below it.
    """
    repo = _grant(repo)
    _run(lambda conn: teams.grant(conn, team, repo))
    _done(f"[bold]{team}[/] has [bold]{repo}[/]")


@team.command
def revoke(team: str, repo: str) -> None:
    """Take a repo's memory back from a team."""
    repo = _grant(repo)
    _run(lambda conn: teams.revoke(conn, team, repo))
    _done(f"[bold]{team}[/] no longer has [bold]{repo}[/]")


async def _prepare(settings: Settings) -> tuple[list[str], int]:
    async with _database(settings) as conn:
        applied = await migrate(conn)
        if settings.embeddings_model:
            try:
                await vectors.prepare(conn, settings.embeddings_model)
            except (FeatureNotSupported, InsufficientPrivilege) as error:
                _fail(
                    "search by meaning needs the pgvector extension, and this database would not add it\n"
                    f"    {error.diag.message_primary}\n"
                    "    Use the [bold]pgvector/pgvector[/] image as compose.yaml does, or see github.com/pgvector/pgvector."
                )
        return applied, len(await members.all(conn))


def _run[T](work: Callable[[AsyncConnection], Awaitable[T]], taken: str = "that name is taken") -> T:
    """Do one piece of work on a migrated database; any failure leaves the database as it was."""

    async def go() -> T:
        async with _database(_settings()) as conn:
            await migrate(conn)
            return await work(conn)

    try:
        return asyncio.run(go())
    except UniqueViolation:
        _fail(taken)
    except Unknown as error:
        _fail(f"there is no {error}")


def _settings() -> Settings:
    try:
        return Settings()
    except ValidationError as error:
        wrong = [
            " ".join([*(f"BUDDIES_{name}".upper() for name in each["loc"]), each["msg"].removeprefix("Value error, ")])
            for each in error.errors()
        ]
        _fail("\n    ".join(wrong))


@asynccontextmanager
async def _database(settings: Settings) -> AsyncIterator[AsyncConnection]:
    try:
        conn = await AsyncConnection.connect(settings.database_url)
    except OperationalError:
        _fail(
            f"cannot reach the database at [bold]{_describe(settings.database_url)}[/]\n"
            "    Start one with [bold]docker compose up -d db[/] or set BUDDIES_DATABASE_URL."
        )
    async with conn:
        yield conn


def _describe(database_url: str) -> str:
    """Where the database is, without the password."""
    info = conninfo_to_dict(database_url)
    return f"{info.get('host', 'localhost')}:{info.get('port', 5432)}/{info.get('dbname', '')}"


def _address(email: str) -> str:
    name, at, domain = email.strip().lower().partition("@")
    if not (name and at and "." in domain) or " " in email.strip():
        _fail(f"[bold]{email}[/] is not an email address")
    return f"{name}@{domain}"


def _grant(repo: str) -> str:
    try:
        return normalize_grant(repo)
    except ValueError:
        _fail(f"[bold]{repo}[/] is not a git remote or an owner like github.com/acme/")


def _table(*columns: str) -> Table:
    table = Table(box=None, pad_edge=False, padding=(0, 3), header_style="dim")
    for column in columns:
        table.add_column(column)
    return table


def _many(count: int, thing: str) -> str:
    return f"{count} {thing}" if count == 1 else f"{count} {thing}s"


def _show(token: str) -> None:
    console.print(f"  [dim]token[/]   [bold]{token}[/]")
    console.print("  [dim]It is stored only as a digest and cannot be shown again.\n")


def _done(message: str) -> None:
    console.print(f"\n  [green]✓[/] {message}\n")


def _fail(message: str) -> None:
    console.print(f"\n  [red]✗[/] {message}\n")
    raise SystemExit(1)
