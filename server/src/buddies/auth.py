from fastmcp.server.auth import AccessToken, AuthProvider, MultiAuth, TokenVerifier
from fastmcp.server.dependencies import get_access_token
from starlette.exceptions import HTTPException
from psycopg_pool import AsyncConnectionPool

from buddies.config import Settings
from buddies.core.models import Member
from buddies.signin import SignIn
from buddies.store import members


def provider(settings: Settings, pool: AsyncConnectionPool) -> AuthProvider:
    """How a request says who it is from: always by a member's token, which a
    server set up for it also gives to a member who signs in."""
    tokens = MemberTokens(pool)
    if not settings.oidc_issuer:
        return tokens
    # The provider's own scopes are for signing in; a member's token has none of them.
    return MultiAuth(server=SignIn(settings, pool), verifiers={"members": tokens}, required_scopes=[])


class MemberTokens(TokenVerifier):
    """Accepts a member's tokens: the one `buddies-server member add` printed, and those given for signing in."""

    def __init__(self, pool: AsyncConnectionPool):
        super().__init__()
        self._pool = pool

    async def verify_token(self, token: str) -> AccessToken | None:
        async with self._pool.connection() as conn:
            member = await members.by_token(conn, token)
        if member is None:
            return None
        return AccessToken(
            token=token,
            client_id=member.name,
            scopes=member.scopes,
            subject=str(member.id),
            claims={"name": member.name, "teams": member.teams},
        )


def current_member() -> Member:
    """The person whose token made the current request."""
    token = get_access_token()
    return Member(id=token.subject, name=token.claims["name"], scopes=token.scopes, teams=token.claims["teams"])


def require(scope: str) -> Member:
    """The member behind a plain HTTP request, which unlike an MCP call is not checked before it gets here."""
    token = get_access_token()
    if token is None:
        raise HTTPException(401, "a member token is required", {"WWW-Authenticate": "Bearer"})
    if scope not in token.scopes:
        raise HTTPException(403, f"this token lacks {scope}")
    return current_member()
