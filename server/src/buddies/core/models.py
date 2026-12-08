from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

READ = "memory:read"
WRITE = "memory:write"
EVERYONE = "everyone"


class Kind(StrEnum):
    PITFALL = "pitfall"
    DECISION = "decision"
    CONVENTION = "convention"
    ENVIRONMENT = "environment"


class Member(BaseModel):
    id: UUID
    name: str
    scopes: list[str]
    teams: list[str] = []


class Team(BaseModel):
    name: str
    members: list[str]
    repos: list[str]


class NewRecord(BaseModel):
    """A lesson as an agent writes it. Kept short because it is injected into other agents' context."""

    kind: Kind
    summary: str = Field(min_length=1, max_length=200)
    detail: str = Field(min_length=1, max_length=1500)
    paths: list[str] = []
    evidence: str | None = Field(default=None, max_length=500)
    supersedes: UUID | None = None


class Record(NewRecord):
    """A stored lesson. Records never change; a newer record replaces one by pointing at it."""

    id: UUID
    author: str
    created_at: datetime
    team: str | None = Field(
        default=None, description="Empty for a lesson about this repo; otherwise the team it holds for, or `everyone`."
    )


class Work(BaseModel):
    """What a member's agent is doing in a repo: work it said it is doing, or files its hooks saw it change."""

    id: UUID
    member: str
    yours: bool = Field(description="True when it is your own user's work, from another session.")
    summary: str | None = Field(description="What the agent said it is working on; empty for files it was seen changing.")
    paths: list[str]
    branch: str | None = Field(description="The branch the files were changed on; empty for work that was only said.")
    minutes: int = Field(description="How many minutes ago it was said, or the files were last changed.")


class CannotSupersede(Exception):
    """The record to replace is in another repo or team, or has already been replaced."""


class NotYourTeam(Exception):
    """A lesson was addressed to a team its author is not in."""


class NoAccess(Exception):
    """The repo was given to the teams named here, and the member is in none of them."""

    def __init__(self, teams: list[str]) -> None:
        super().__init__(teams)
        self.teams = teams


class Unknown(Exception):
    """No team or member has this name."""
