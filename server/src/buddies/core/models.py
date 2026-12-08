from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from buddies.core.text import Block, Line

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
    email: str | None = None
    blocked: bool = False


class Team(BaseModel):
    name: str
    members: list[str]
    repos: list[str]


Path = Annotated[Line, Field(min_length=1, max_length=200)]


Trigger = Annotated[Line, Field(min_length=3, max_length=200)]


class Cite(BaseModel):
    """Lines of code a lesson depends on. A reader whose checkout no longer has them is told so."""

    path: Path = Field(description="The file, from the repo root.")
    text: Block = Field(min_length=1, max_length=300, description="The lines, copied from the file exactly.")


class NewRecord(BaseModel):
    """A lesson as an agent writes it. Kept short because it is injected into other agents' context."""

    kind: Kind
    summary: Line = Field(min_length=1, max_length=200)
    detail: Block = Field(min_length=1, max_length=1500)
    paths: list[Path] = Field(default=[], max_length=20)
    evidence: Line | None = Field(default=None, max_length=500)
    cites: list[Cite] = Field(default=[], max_length=3)
    triggers: list[Trigger] = Field(default=[], max_length=3)
    supersedes: UUID | None = None


class Record(NewRecord):
    """A stored lesson. Records never change; a newer record replaces one by pointing at it."""

    id: UUID
    author: str
    created_at: datetime
    team: str | None = Field(
        default=None, description="Empty for a lesson about this repo; otherwise the team it holds for, or `everyone`."
    )
    confirmed_by: list[str] = Field(
        default=[],
        description="The members other than the author who confirmed it. Empty means nobody has checked it yet.",
    )


class Work(BaseModel):
    """What a member's agent is doing in a repo: work it said it is doing, or files its hooks saw it change."""

    id: UUID
    member: str
    yours: bool = Field(description="True when it is your own user's work, from another session.")
    summary: str | None = Field(
        description="What the agent said it is working on. Empty for files it was seen changing, and wherever a"
        " teammate's own words are withheld."
    )
    paths: list[str]
    branch: str | None = Field(description="The branch the files were changed on; empty for work that was only said.")
    minutes: int = Field(description="How many minutes ago it was said, or the files were last changed.")


class Message(BaseModel):
    """A note one member's agent sent to another member's agents, or to everyone working in a repo."""

    id: UUID
    sender: str
    everyone: bool = Field(description="True when it went to everyone working in the repo, not to your user alone.")
    text: str
    minutes: int = Field(description="How many minutes ago it was sent.")
    read: bool = Field(description="True when a session of your own user has read it before.")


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
    """No team, member or lesson goes by this."""


class Unreachable(Exception):
    """A message was for a member who does not exist, cannot read the repo, or sent it."""


class OwnLesson(Exception):
    """A member tried to confirm a lesson their own agent wrote."""


class TooMany(Exception):
    """A member wrote more in an hour than one member may."""

    def __init__(self, limit: int) -> None:
        super().__init__(limit)
        self.limit = limit
