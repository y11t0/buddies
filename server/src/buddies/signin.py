"""Signing in through the company's identity provider.

FastMCP's OIDC proxy does the work. To agents and to the `buddies` client it
is an OAuth authorization server; to the identity provider it is the one
application registered there. What is added here is who gets in and what they
are given: a person is the member whose address the provider vouches for, and
for signing in they are given a token like the one `member add` prints. Past
this point a member is known by their tokens alone, signed in or not.
"""

from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.oidc_proxy import OIDCProxy
from key_value.aio.stores.memory import MemoryStore
from mcp.server.auth.provider import AuthorizationCode, TokenError
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from psycopg_pool import AsyncConnectionPool

from buddies.config import Settings
from buddies.store import members


IN_PROGRESS = 10_000


class SignIn(OIDCProxy):
    def __init__(self, settings: Settings, pool: AsyncConnectionPool) -> None:
        super().__init__(
            config_url=f"{settings.oidc_issuer.rstrip('/')}/.well-known/openid-configuration",
            client_id=settings.oidc_client_id,
            client_secret=settings.oidc_client_secret,
            base_url=settings.url,
            required_scopes=["openid", "email"],
            # The ID token says who signed in; the access tokens of some providers say nothing.
            verify_id_token=True,
            # An agent may say which server it signs in for. The provider has no use for that, and some refuse it.
            forward_resource=False,
            # A token goes only to a program on the machine of whoever signed in.
            allowed_client_redirect_uris=["http://localhost:*", "http://127.0.0.1:*"],
            # Nothing of a sign-in is needed once it is over, so none of it is kept on disk.
            # Anyone can start one, so the oldest go when there are this many.
            client_storage=MemoryStore(max_entries_per_collection=IN_PROGRESS),
        )
        self._pool = pool

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        """Give whoever signed in a token of their own, if they are a member."""
        proxied = await super().exchange_authorization_code(client, authorization_code)
        person = await super().verify_token(proxied.access_token)
        claims = person.claims if person else {}
        email = claims.get("email")
        if not email or claims.get("email_verified") in (False, "false"):
            raise TokenError("invalid_grant", "the identity provider did not vouch for an email address")
        async with self._pool.connection() as conn:
            member = await members.by_email(conn, email)
            token = await members.issue(conn, member) if member else None
        # Raised out here: a TokenError cannot be changed, and leaving the block with it would try to.
        if token is None:
            raise TokenError("invalid_grant", f"{email} is not a member of this Buddies server")
        return OAuthToken(access_token=token)

    async def verify_token(self, token: str) -> AccessToken | None:
        """The proxy's own tokens are handed to nobody, so none is taken."""
        return None
