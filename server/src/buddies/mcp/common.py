"""What the tools share: the repo argument, and the refusals a member can meet in any of them."""

from typing import Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field

from buddies.core.models import NoAccess, TooMany

# Told to the agent about a tool that changes nothing, so that it can run it
# without asking its user or, as Codex does, a reviewer first.
READ_ONLY = {"readOnlyHint": True}

Repo = Annotated[str, Field(description="Git remote of the repository you are working in (`git remote get-url origin`).")]


def no_access(error: NoAccess) -> ToolError:
    return ToolError(
        f"This repo is limited to these teams: {', '.join(error.teams)}."
        " You are in none of them; ask whoever runs the Buddies server to add you."
    )


def too_many(error: TooMany) -> ToolError:
    return ToolError(
        f"You have done this {error.limit} times in the last hour, which is the most one member may."
        " Keep only what matters and try again later."
    )
