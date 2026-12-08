"""A stand-in for a company's identity provider.

It speaks OpenID Connect as far as a sign-in needs: discovery, the page the
browser is sent to, the exchange of a code for tokens, and the keys its tokens
are signed with. Whoever the test names as `at_the_browser` is signed in
without being asked anything.
"""

import base64
import secrets
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route

CLIENT_ID = "buddies-at-acme"
CLIENT_SECRET = "a-secret-the-idp-gave-the-server"


class IdentityProvider:
    def __init__(self, url: str) -> None:
        self.url = url
        self.at_the_browser: dict = {}
        """The claims of the person who is signed in at the identity provider."""
        self.asked: list[dict[str, str]] = []
        """What each sign-in that reached us came with."""
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self._codes: dict[str, dict] = {}
        self.app = Starlette(
            routes=[
                Route("/.well-known/openid-configuration", self._configuration),
                Route("/authorize", self._authorize),
                Route("/token", self._token, methods=["POST"]),
                Route("/keys", self._keys),
            ]
        )

    async def _configuration(self, request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "issuer": self.url,
                "authorization_endpoint": f"{self.url}/authorize",
                "token_endpoint": f"{self.url}/token",
                "jwks_uri": f"{self.url}/keys",
                "response_types_supported": ["code"],
                "subject_types_supported": ["public"],
                "id_token_signing_alg_values_supported": ["RS256"],
                "scopes_supported": ["openid", "email", "profile"],
                "code_challenge_methods_supported": ["S256"],
            }
        )

    async def _authorize(self, request: Request) -> RedirectResponse:
        asked = request.query_params
        assert asked["client_id"] == CLIENT_ID and asked["response_type"] == "code"
        self.asked.append(dict(asked))
        code = secrets.token_urlsafe(16)
        self._codes[code] = {"person": dict(self.at_the_browser), "nonce": asked.get("nonce")}
        return RedirectResponse(f"{asked['redirect_uri']}?code={code}&state={asked['state']}", status_code=302)

    async def _token(self, request: Request) -> JSONResponse:
        form = await request.form()
        signed_in = self._codes.pop(form.get("code", ""), None)
        application = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        if signed_in is None or request.headers.get("authorization") != f"Basic {application}":
            return JSONResponse({"error": "invalid_grant"}, status_code=400)
        now = int(time.time())
        claims = signed_in["person"] | {"iss": self.url, "aud": CLIENT_ID, "iat": now, "exp": now + 3600}
        if signed_in["nonce"]:
            claims["nonce"] = signed_in["nonce"]
        return JSONResponse(
            {
                # Opaque, as Google's are: only the ID token says who signed in.
                "access_token": secrets.token_urlsafe(24),
                "id_token": jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": "one"}),
                "token_type": "Bearer",
                "expires_in": 3600,
                "scope": "openid email",
            }
        )

    async def _keys(self, request: Request) -> JSONResponse:
        key = jwt.algorithms.RSAAlgorithm.to_jwk(self._key.public_key(), as_dict=True)
        return JSONResponse({"keys": [key | {"kid": "one", "use": "sig", "alg": "RS256"}]})


@contextmanager
def running() -> Iterator[IdentityProvider]:
    """The identity provider on a port of this machine, for as long as the block lasts."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    idp = IdentityProvider(f"http://127.0.0.1:{port}")
    server = uvicorn.Server(uvicorn.Config(idp.app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    try:
        yield idp
    finally:
        server.should_exit = True
        thread.join()
