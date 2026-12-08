"""The repo argument every tool takes, and the answer for a repo the member may not use."""

from typing import Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field

from buddies.core.models import NoAccess

Repo = Annotated[str, Field(description="Git remote of the repository you are working in (`git remote get-url origin`).")]


def no_access(error: NoAccess) -> ToolError:
    return ToolError(
        f"This repo is limited to these teams: {', '.join(error.teams)}."
        " You are in none of them; ask whoever runs the Buddies server to add you."
    )
