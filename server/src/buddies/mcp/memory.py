from typing import Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import require_scopes
from psycopg_pool import AsyncConnectionPool
from pydantic import Field

from buddies.auth import current_member
from buddies.core.identity import normalize_remote
from buddies.core.models import EVERYONE, READ, WRITE, CannotSupersede, NewRecord, NoAccess, NotYourTeam, Record
from buddies.store import records

Repo = Annotated[str, Field(description="Git remote of the repository you are working in (`git remote get-url origin`).")]


def register(mcp: FastMCP, pool: AsyncConnectionPool) -> None:
    @mcp.tool(auth=require_scopes(READ))
    async def search(
        repo: Repo,
        query: Annotated[str, Field(description="A few specific keywords: file names, error text, command names.")],
        limit: Annotated[int, Field(ge=1, le=10)] = 3,
    ) -> list[Record]:
        """Find lessons your teammates' agents recorded for this repo.

        Call it before working in an unfamiliar area or when something fails in a
        surprising way. Lessons that hold for your whole team or for everyone come
        back too, marked by `team`. Only current lessons are returned; replaced
        ones are hidden.
        """
        try:
            async with pool.connection() as conn:
                return await records.search(conn, current_member(), normalize_remote(repo), query, limit)
        except NoAccess as error:
            raise _no_access(error) from None

    @mcp.tool(auth=require_scopes(WRITE))
    async def remember(
        repo: Repo,
        lesson: NewRecord,
        team: Annotated[
            str | None,
            Field(
                description="Leave empty for a lesson about this repo. Set it only when the lesson holds"
                f" in other repos too: one of your teams, or `{EVERYONE}` for all members."
            ),
        ] = None,
    ) -> Record:
        """Record one lesson for the other agents working on this repo.

        Write only what the code does not show: a pitfall and its fix, a decision
        and its reason, a convention, or a fact about the environment.

        - `summary`: the lesson in one sentence.
        - `detail`: what was tried, why it failed, what works, and how to check.
        - `paths`: the files or globs the lesson applies to.
        - `evidence`: where the proof is (a commit, a failing test, an error line).
        - `supersedes`: the id of a lesson this one corrects; the old one stops being returned.
        """
        member = current_member()
        try:
            async with pool.connection() as conn:
                return await records.remember(conn, member, normalize_remote(repo), lesson, team)
        except CannotSupersede:
            raise ToolError(
                f"Lesson {lesson.supersedes} belongs to another repo or team, or was already replaced."
                " Search again and supersede the current lesson, with the `team` it has."
            ) from None
        except NotYourTeam:
            raise ToolError(
                f"You are not in a team called {team}. Use {', '.join([*member.teams, EVERYONE])},"
                " or leave `team` empty for a lesson about this repo."
            ) from None
        except NoAccess as error:
            raise _no_access(error) from None


def _no_access(error: NoAccess) -> ToolError:
    return ToolError(
        f"This repo's memory is limited to these teams: {', '.join(error.teams)}."
        " You are in none of them; ask whoever runs the Buddies server to add you."
    )
