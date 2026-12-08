"""Plain HTTP endpoints for the `buddies` client, which calls them from agent hooks."""

from uuid import UUID

from fastmcp import FastMCP
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, ValidationError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from buddies.auth import require
from buddies.core.identity import normalize_remote
from buddies.core.models import READ, NoAccess
from buddies.store import records


class Recall(BaseModel):
    """The files an agent is about to touch, and the lessons its session was already given."""

    repo: str
    files: list[str] = Field(min_length=1, max_length=50)
    seen: list[UUID] = Field(default=[], max_length=500)


def register(mcp: FastMCP, pool: AsyncConnectionPool) -> None:
    @mcp.custom_route("/whoami", methods=["GET"])
    async def whoami(request: Request) -> JSONResponse:
        member = require(READ)
        return JSONResponse({"name": member.name, "teams": member.teams, "scopes": member.scopes})

    @mcp.custom_route("/recall", methods=["POST"])
    async def recall(request: Request) -> JSONResponse:
        member = require(READ)
        try:
            ask = Recall.model_validate_json(await request.body())
            async with pool.connection() as conn:
                found = await records.anchored(conn, member, normalize_remote(ask.repo), ask.files, ask.seen, limit=3)
        except (ValidationError, ValueError) as error:
            raise HTTPException(422, str(error)) from None
        except NoAccess as error:
            raise HTTPException(403, f"this repo's memory is limited to: {', '.join(error.teams)}") from None
        return JSONResponse({"lessons": [record.model_dump(mode="json") for record in found]})
