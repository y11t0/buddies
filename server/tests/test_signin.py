"""A member signs in through the company's identity provider and is given a token of their own."""

import base64
import hashlib
import re
import secrets
from collections.abc import Callable, Iterator
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from psycopg import AsyncConnection, connect
from starlette.testclient import TestClient

import idp
from served import serving
from buddies.app import create_app
from buddies.config import Settings
from buddies.core.models import READ, WRITE
from buddies.store import members

HERE = "http://127.0.0.1"
BACK = "http://127.0.0.1:7777/callback"
ADA = {"sub": "idp-1", "email": "Ada@Acme.dev", "email_verified": True}
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
AS_AGENT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture(scope="module")
def provider() -> Iterator[idp.IdentityProvider]:
    with serving(idp.IdentityProvider) as provider:
        yield provider


@pytest.fixture
def http(database_url: str, provider: idp.IdentityProvider) -> Iterator[TestClient]:
    """A server set up for sign-in, on an empty database, with this test as the browser."""
    with connect(database_url) as setup:
        setup.execute("truncate members, repos, teams cascade")
    provider.asked.clear()
    application = {"oidc_client_id": idp.CLIENT_ID, "oidc_client_secret": idp.CLIENT_SECRET}
    settings = Settings(database_url=database_url, url=HERE, oidc_issuer=provider.url, **application)
    app = create_app(settings).http_app(stateless_http=True)
    with TestClient(app, base_url=HERE, follow_redirects=False) as client:
        yield client


@pytest.fixture
def member(database_url: str) -> Callable[..., None]:
    def member(name: str, email: str | None) -> None:
        with connect(database_url) as setup:
            setup.execute("insert into members (name, scopes, email) values (%s, %s, %s)", (name, [READ, WRITE], email))

    return member


def sign_in(http: TestClient, back: str = BACK) -> httpx2.Response:
    """What a client does to sign in whoever is at the browser, up to the server's answer."""
    registration = {"client_name": "buddies", "redirect_uris": [back], "token_endpoint_auth_method": "none"}
    client = http.post("/register", json=registration).json()["client_id"]
    verifier = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    ask = {"response_type": "code", "client_id": client, "redirect_uri": back, "state": "s1", "resource": f"{HERE}/mcp"}
    proof = {"code_challenge": challenge, "code_challenge_method": "S256"}

    consent = http.get(http.get("/authorize", params=ask | proof).headers["location"])
    form = dict(re.findall(r'name="(txn_id|csrf_token)" value="([^"]+)"', consent.text))
    to_provider = http.post("/consent", data=form | {"action": "approve"}).headers["location"]
    to_server = httpx2.get(to_provider).headers["location"]
    to_client = urlsplit(http.get(to_server).headers["location"])
    assert f"{to_client.scheme}://{to_client.netloc}{to_client.path}" == back
    code = parse_qs(to_client.query)["code"][0]
    exchange = {"grant_type": "authorization_code", "code": code, "redirect_uri": back, "client_id": client}
    return http.post("/token", data=exchange | {"code_verifier": verifier})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_a_member_who_signs_in_is_given_a_token_of_their_own(
    http: TestClient, provider: idp.IdentityProvider, member: Callable[..., None]
) -> None:
    member("ada", "ada@acme.dev")
    provider.at_the_browser = ADA

    granted = sign_in(http)
    assert granted.status_code == 200
    assert granted.json() == {"access_token": granted.json()["access_token"], "token_type": "Bearer"}
    token = granted.json()["access_token"]
    assert token.startswith("bud_")
    # The provider is asked for who it is and nothing more, and is not told which agent asked.
    [asked] = provider.asked
    assert asked["scope"] == "openid email" and asked["redirect_uri"] == f"{HERE}/auth/callback"
    assert "resource" not in asked

    # It is a member's token like any other: for the hook's endpoints and for the tools.
    assert http.get("/whoami", headers=bearer(token)).json()["name"] == "ada"
    assert http.post("/mcp", json=LIST_TOOLS, headers=bearer(token) | AS_AGENT).status_code == 200

    # Another machine signs in and gets its own, and the first goes on working.
    other = sign_in(http, back="http://localhost:9911/callback").json()["access_token"]
    assert other != token
    assert [http.get("/whoami", headers=bearer(each)).status_code for each in (token, other)] == [200, 200]


@pytest.mark.parametrize(
    ("at_the_browser", "why"),
    [
        (ADA | {"email": "mallory@acme.dev"}, "mallory@acme.dev is not a member of this Buddies server"),
        (ADA | {"email": "grace@acme.dev"}, "grace@acme.dev is not a member of this Buddies server"),
        (ADA | {"email_verified": False}, "the identity provider did not vouch for an email address"),
        ({"sub": "idp-1"}, "the identity provider did not vouch for an email address"),
    ],
    ids=["a stranger", "a blocked member", "an address nobody checked", "no address"],
)
def test_nobody_but_a_member_gets_in(
    http: TestClient,
    provider: idp.IdentityProvider,
    member: Callable[..., None],
    database_url: str,
    at_the_browser: dict,
    why: str,
) -> None:
    member("ada", "ada@acme.dev")
    member("grace", "grace@acme.dev")
    with connect(database_url) as setup:
        setup.execute("update members set blocked_at = now() where name = 'grace'")
    provider.at_the_browser = at_the_browser

    refused = sign_in(http)
    assert (refused.status_code, refused.json()) == (401, {"error": "invalid_grant", "error_description": why})
    with connect(database_url) as look:
        assert look.execute("select count(*) from tokens").fetchone() == (0,)


def test_a_token_is_sent_only_to_the_machine_of_whoever_signs_in(http: TestClient) -> None:
    elsewhere = {"client_name": "x", "redirect_uris": ["https://elsewhere.example/callback"]}
    assert http.post("/register", json=elsewhere | {"token_endpoint_auth_method": "none"}).status_code == 400


def test_an_agent_without_a_token_is_told_where_to_sign_in(http: TestClient) -> None:
    refused = http.post("/mcp", json=LIST_TOOLS, headers=AS_AGENT)
    assert refused.status_code == 401
    assert f'resource_metadata="{HERE}/.well-known/oauth-protected-resource/mcp"' in refused.headers["www-authenticate"]
    offered = http.get("/.well-known/oauth-authorization-server").json()
    assert offered["authorization_endpoint"] == f"{HERE}/authorize"
    assert offered["registration_endpoint"] == f"{HERE}/register"

    # The proxy's own tokens are given to nobody, and nothing but a member's token is taken.
    assert http.get("/whoami", headers=bearer("not-a-token")).status_code == 401


def test_a_server_without_sign_in_offers_none(database_url: str) -> None:
    app = create_app(Settings(database_url=database_url)).http_app(stateless_http=True)
    with TestClient(app) as plain:
        assert plain.get("/.well-known/oauth-authorization-server").status_code == 404
    with pytest.raises(ValueError, match="sign-in needs BUDDIES_URL"):
        Settings(database_url=database_url, oidc_issuer="https://accounts.example")
    assert Settings(database_url=database_url, oidc_issuer="", url="").oidc_issuer is None


@pytest.mark.anyio
async def test_a_member_s_tokens_can_all_be_replaced_by_a_new_one(conn: AsyncConnection) -> None:
    first = await members.add(conn, "ada", [READ, WRITE], "Ada@Acme.dev")
    ada = await members.by_email(conn, "ada@ACME.dev")
    second = await members.issue(conn, ada)
    assert await members.by_token(conn, first) == await members.by_token(conn, second) == ada

    third = await members.reissue(conn, "ada")
    assert [await members.by_token(conn, old) for old in (first, second)] == [None, None]
    assert await members.by_token(conn, third) == ada
