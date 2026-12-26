"""A server can be for a company's repos alone, and then keeps nothing about any other."""

from collections.abc import Callable

import pytest
from psycopg import connect
from pydantic import ValidationError
from starlette.testclient import TestClient

from buddies.config import Settings
from buddies.core.identity import covered
from conftest import ask_on, call_on, server

OURS = "git@github.com:Acme/shop.git"
THEIRS = "https://github.com/ada/diary.git"
Signed = Callable[..., dict[str, str]]


def scope(value: str) -> list[str]:
    return Settings(repos=value).repos


def test_a_scope_names_hosts_owners_and_repos() -> None:
    assert scope("") == []
    assert scope(" github.com/acme/, git@github.com:ada/shop.git ,") == ["github.com/acme", "github.com/ada/shop"]
    assert scope("https://Git.Acme.dev/, git.acme.io:8443") == ["git.acme.dev", "git.acme.io"]
    for mistake in ("acme", "github.com/acme, shop"):
        with pytest.raises(ValidationError):
            scope(mistake)


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        (OURS, True),
        ("https://github.com/acme/shop", True),
        ("ssh://git@git.acme.dev:2222/platform/tools/ci.git", True),
        ("git@github.com:ada/shop.git", True),
        (THEIRS, False),
        ("git@github.com:acme-labs/shop.git", False),
        ("git@github.com:ada/shop-notes.git", False),
        ("https://evil.dev/github.com/acme/shop", False),
        ("/srv/git/shop.git", False),
        ("", False),
    ],
)
def test_a_repo_is_covered_below_what_the_scope_names(remote: str, expected: bool) -> None:
    assert covered(["github.com/acme", "github.com/ada/shop", "git.acme.dev"], remote) is expected
    assert covered([], remote)


def test_nothing_is_kept_about_a_repo_outside_the_scope(
    database_url: str, http: TestClient, signed: Signed
) -> None:
    ada = signed("ada")
    lesson = {"kind": "environment", "summary": "Mondays are for the garden", "detail": "Every week."}
    calls = {
        "search": {"query": "garden"},
        "remember": {"lesson": lesson},
        "pending": {},
        "claim": {"summary": "Write about Monday"},
        "working": {},
        "send": {"text": "Look at my diary"},
        "inbox": {},
    }

    with server(database_url, repos="github.com/acme") as company:
        tools = {tool["name"] for tool in ask_on(company, ada, "tools/list")["tools"]}
        assert tools - {"confirm"} == set(calls)
        for tool, arguments in calls.items():
            refused = call_on(company, ada, tool, repo=THEIRS, **arguments)
            assert refused["isError"] and "only for github.com/acme" in refused["content"][0]["text"]
            assert not call_on(company, ada, tool, repo=OURS, **arguments).get("isError")

        touch = {"repo": THEIRS, "files": ["monday.md"], "editing": True}
        assert company.post("/touch", json=touch, headers=ada).status_code == 403
        for route in ("/triggered", "/working", "/decisions", "/pending", "/inbox"):
            assert company.get(route, params={"repo": THEIRS}, headers=ada).status_code == 403
            assert company.get(route, params={"repo": OURS}, headers=ada).status_code == 200
        assert company.get("/whoami", headers=ada).json()["repos"] == ["github.com/acme"]

    with connect(database_url) as conn:
        assert conn.execute("select remote from repos").fetchall() == [("github.com/Acme/shop",)]


def test_an_agent_is_told_the_scope_when_it_connects(
    database_url: str, http: TestClient, signed: Signed
) -> None:
    ada = signed("ada")
    hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}

    with server(database_url, repos="github.com/acme") as company:
        assert "these repos alone, going by their git remote: github.com/acme." in ask_on(
            company, ada, "initialize", **hello
        )["instructions"]
    assert "these repos alone" not in ask_on(http, ada, "initialize", **hello)["instructions"]
