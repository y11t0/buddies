import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from cyclopts import App
from psycopg import AsyncConnection, OperationalError
from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import UniqueViolation
from rich.console import Console
from rich.padding import Padding
from rich.table import Table

from buddies import __version__
from buddies.app import create_app
from buddies.banner import banner
from buddies.config import Settings
from buddies.core.models import READ, WRITE, Member
from buddies.store import members
from buddies.store.schema import migrate

app = App(
    name="buddies-server",
    help="Shared memory and coordination server for a team's coding agents.",
    version=__version__,
)
member = App(name="member", help="Manage the people whose agents may connect.")
app.command(member)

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
    settings = Settings()
    applied, people = asyncio.run(_prepare(settings))

    console.print(banner("server"))
    facts = Table.grid(padding=(0, 3))
    facts.add_row("[dim]mcp", f"http://{settings.host}:{settings.port}/mcp")
    facts.add_row("[dim]database", _describe(settings.database_url))
    facts.add_row("[dim]schema", f"applied {', '.join(applied)}" if applied else "up to date")
    facts.add_row("[dim]members", str(people) if people else "none yet, run [bold]buddies-server member add NAME")
    console.print(Padding(facts, (0, 2, 1, 2), expand=False))

    create_app(settings).run(
        transport="http", host=settings.host, port=settings.port, stateless_http=True, show_banner=False
    )


@member.command
def add(name: str, *, read_only: bool = False) -> None:
    """Create a member and print their token.

    Parameters
    ----------
    name
        Who the token belongs to. Shown as the author of the lessons their agents record.
    read_only
        Issue a token that can search but not record.
    """
    scopes = [READ] if read_only else [READ, WRITE]
    try:
        token = asyncio.run(_add(Settings(), name, scopes))
    except UniqueViolation:
        _fail(f"a member named [bold]{name}[/] already exists")
    console.print(f"\n  [green]✓[/] member [bold]{name}[/] created\n")
    console.print(f"  [dim]token[/]   [bold]{token}[/]")
    console.print("  [dim]It is stored only as a digest and cannot be shown again.\n")


@member.command(name="list")
def list_() -> None:
    """Show every member and what their token may do."""
    people = asyncio.run(_list(Settings()))
    table = Table(box=None, pad_edge=False, padding=(0, 3), header_style="dim")
    table.add_column("name")
    table.add_column("access")
    for person in people:
        table.add_row(person.name, "read, write" if WRITE in person.scopes else "read")
    console.print(Padding(table if people else "[dim]no members yet", (1, 2), expand=False))


async def _prepare(settings: Settings) -> tuple[list[str], int]:
    async with _database(settings) as conn:
        return await migrate(conn), len(await members.all(conn))


async def _add(settings: Settings, name: str, scopes: list[str]) -> str:
    async with _database(settings) as conn:
        await migrate(conn)
        return await members.add(conn, name, scopes)


async def _list(settings: Settings) -> list[Member]:
    async with _database(settings) as conn:
        await migrate(conn)
        return await members.all(conn)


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


def _fail(message: str) -> None:
    console.print(f"\n  [red]✗[/] {message}\n")
    raise SystemExit(1)
