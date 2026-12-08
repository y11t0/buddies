"""Plain HTTP endpoints for the `buddies` client, which calls them from agent hooks."""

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
from buddies.core.identity import normalize_remote
from buddies.core.models import READ, WRITE, NoAccess, Path, TooMany
from buddies.core.text import Line
from buddies.store import records, work


class Touch(BaseModel):
    """The files an agent is about to read or edit, and what its session was already told."""

    repo: str
    branch: Annotated[Line, Field(max_length=200, pattern=r"^\S*$")] = ""
    files: list[Path] = Field(min_length=1, max_length=50)
    editing: bool = False
    seen: list[UUID] = Field(default=[], max_length=500)


def register(mcp: FastMCP, pool: AsyncConnectionPool) -> None:
    @mcp.custom_route("/whoami", methods=["GET"])
    async def whoami(request: Request) -> JSONResponse:
        member = require(READ)
        return JSONResponse({"name": member.name, "teams": member.teams, "scopes": member.scopes})

    @mcp.custom_route("/touch", methods=["POST"])
    async def touch(request: Request) -> JSONResponse:
        """Lessons about the files and teammates' work on them; an edit is also noted for the others."""
        member = require(READ)
        with _refusals():
            ask = Touch.model_validate_json(await request.body())
            remote = normalize_remote(ask.repo)
            async with pool.connection() as conn:
                if ask.editing and WRITE in member.scopes:
                    await work.edited(conn, member, remote, ask.branch, ask.files)
                lessons = await records.anchored(conn, member, remote, ask.files, ask.seen, limit=3)
                others = await work.near(conn, member, remote, ask.branch, ask.files, ask.seen, limit=5)
        return JSONResponse({"lessons": _plain(lessons), "work": _plain(others)})

    @mcp.custom_route("/working", methods=["GET"])
    async def working(request: Request) -> JSONResponse:
        member = require(READ)
        with _refusals():
            remote = normalize_remote(request.query_params.get("repo", ""))
            async with pool.connection() as conn:
                found = await work.everyone(conn, member, remote)
        return JSONResponse({"work": _plain(found)})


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
    except TooMany as error:
        raise HTTPException(429, f"one member may do this {error.limit} times an hour") from None
