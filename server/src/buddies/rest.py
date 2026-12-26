"""Plain HTTP endpoints for the `buddies` client, which calls them from agent hooks and for people."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastmcp import FastMCP
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, ValidationError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from buddies.auth import require
from buddies.core.identity import covered, normalize_remote
from buddies.core.models import READ, WRITE, NoAccess, NotYourTeam, OwnLesson, Path, TooMany, Unknown
from buddies.core.text import Line
from buddies.store import messages, records, work


class Touch(BaseModel):
    """The files an agent is about to read or edit, and what its session was already given or pointed to.

    At the start of a turn there are no files yet, and only what waits for the member is asked for.
    """

    repo: str
    branch: Annotated[Line, Field(max_length=200, pattern=r"^\S*$")] = ""
    files: list[Path] = Field(default=[], max_length=50)
    editing: bool = False
    seen: list[UUID] = Field(default=[], max_length=500)
    noted: list[UUID] = Field(default=[], max_length=500)


class Confirm(BaseModel):
    id: UUID


def register(mcp: FastMCP, pool: AsyncConnectionPool, scope: list[str]) -> None:
    def named(repo: str) -> str:
        if not covered(scope, repo):
            raise HTTPException(403, f"this server is only for: {', '.join(scope)}")
        return normalize_remote(repo)

    @mcp.custom_route("/whoami", methods=["GET"])
    async def whoami(request: Request) -> JSONResponse:
        """Who the token is for, and the repos the server is for: a client sends nothing about any other."""
        member = require(READ)
        return JSONResponse({"name": member.name, "teams": member.teams, "scopes": member.scopes, "repos": scope})

    @mcp.custom_route("/touch", methods=["POST"])
    async def touch(request: Request) -> JSONResponse:
        """What an agent's hook may put in front of the model: confirmed lessons and facts about others' work.

        Lessons that only their author stands behind are counted, not given, and
        of a message only who sent it and when. An edit is also noted, so that
        the others can be told in turn. The lessons given are counted, those
        the hook gave for a trigger too, which `seen` names by the next call.
        """
        member = require(READ)
        with _refusals():
            ask = Touch.model_validate_json(await request.body())
            remote = named(ask.repo)
            async with pool.connection() as conn:
                if ask.editing and WRITE in member.scopes:
                    await work.edited(conn, member, remote, ask.branch, ask.files)
                found = await records.about(conn, member, remote, ask.files)
                others = await work.near(conn, member, remote, ask.branch, ask.files, ask.seen, limit=5)
                sent = await messages.waiting(conn, member, remote)
                lessons = [lesson for lesson in found.given if lesson.id not in ask.seen][:3]
                await records.note_given(conn, member, [*ask.seen, *(lesson.id for lesson in lessons)])
        waiting = [str(lesson.id) for lesson in found.waiting if lesson.id not in ask.noted]
        unsaid = [message.model_dump(mode="json", exclude={"text"}) for message in sent if message.id not in ask.noted]
        return JSONResponse({"lessons": _plain(lessons), "waiting": waiting, "work": _plain(others), "messages": unsaid})

    @mcp.custom_route("/triggered", methods=["GET"])
    async def triggered(request: Request) -> JSONResponse:
        """The lessons a hook gives when a command, or what it printed, has one of their triggers.

        The hook keeps them for a while and looks for the triggers itself, so
        what an agent runs and what comes out of it never leave its machine.
        """
        member = require(READ)
        with _refusals():
            remote = named(request.query_params.get("repo", ""))
            async with pool.connection() as conn:
                found = await records.triggered(conn, member, remote)
        return JSONResponse({"lessons": _plain(found)})

    @mcp.custom_route("/working", methods=["GET"])
    async def working(request: Request) -> JSONResponse:
        member = require(READ)
        with _refusals():
            remote = named(request.query_params.get("repo", ""))
            async with pool.connection() as conn:
                found = await work.everyone(conn, member, remote)
        return JSONResponse({"work": _plain(found)})

    @mcp.custom_route("/pending", methods=["GET"])
    async def pending(request: Request) -> JSONResponse:
        """The repo's lessons that are waiting for a member other than their author, for a person to read."""
        member = require(READ)
        with _refusals():
            remote = named(request.query_params.get("repo", ""))
            async with pool.connection() as conn:
                found = await records.about(conn, member, remote, None)
        return JSONResponse({"lessons": _plain(found.waiting)})

    @mcp.custom_route("/inbox", methods=["GET"])
    async def inbox(request: Request) -> JSONResponse:
        """The messages sent to the member in the repo these last days, for a person: looking reads none of them."""
        member = require(READ)
        with _refusals():
            remote = named(request.query_params.get("repo", ""))
            async with pool.connection() as conn:
                found = await messages.recent(conn, member, remote)
        return JSONResponse({"messages": _plain(found)})

    @mcp.custom_route("/confirm", methods=["POST"])
    async def confirm(request: Request) -> JSONResponse:
        member = require(WRITE)
        with _refusals():
            ask = Confirm.model_validate_json(await request.body())
            async with pool.connection() as conn:
                lesson = await records.confirm(conn, member, ask.id)
        return JSONResponse({"lesson": lesson.model_dump(mode="json")})


def _plain(models: list[BaseModel]) -> list[dict]:
    return [model.model_dump(mode="json") for model in models]


@contextmanager
def _refusals() -> Iterator[None]:
    try:
        yield
    except (ValidationError, ValueError) as error:
        raise HTTPException(422, str(error)) from None
    except NoAccess as error:
        raise HTTPException(403, f"this repo is limited to: {', '.join(error.teams)}") from None
    except NotYourTeam as error:
        raise HTTPException(403, f"this lesson belongs to the team {error}") from None
    except Unknown as error:
        raise HTTPException(404, f"there is no {error}") from None
    except OwnLesson:
        raise HTTPException(409, "your own agent wrote this lesson; it takes another member to confirm it") from None
    except TooMany as error:
        raise HTTPException(429, f"one member may do this {error.limit} times an hour") from None
