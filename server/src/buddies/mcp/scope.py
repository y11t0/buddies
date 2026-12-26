"""Keeps the tools to the repos the server is for, whichever tool is called."""

import mcp.types as mt
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult

from buddies.core.identity import covered


class Within(Middleware):
    """Turns down a call about any other repo before the tool sees it, so that nothing of it is kept."""

    def __init__(self, scope: list[str]) -> None:
        self._scope = scope

    async def on_call_tool(
        self, context: MiddlewareContext[mt.CallToolRequestParams], call_next: CallNext[mt.CallToolRequestParams, ToolResult]
    ) -> ToolResult:
        repo = (context.message.arguments or {}).get("repo")
        if repo is not None and not covered(self._scope, str(repo)):
            raise ToolError(
                f"This server keeps memory only for {', '.join(self._scope)}, and this repo is not part of it."
                " Nothing was kept of your call. Do without the buddies tools in this repo."
            )
        return await call_next(context)
