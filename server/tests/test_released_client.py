"""The client of the last release against this server.

A team updates its server first and each developer's client later, so a client that is
already out there has to go on working, and what it tells an agent has to stay true.
"""

import json
import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from buddies.app import create_app
from buddies.config import Settings
from served import serving

CLIENT = os.environ.get("BUDDIES_RELEASED_CLIENT")
SHOP = "git@github.com:acme/shop.git"
Signed = Callable[..., dict[str, str]]
Call = Callable[..., dict]
Run = Callable[..., str]

pytestmark = pytest.mark.skipif(not CLIENT, reason="BUDDIES_RELEASED_CLIENT names no client to try")


@pytest.fixture
def buddies(database_url: str, signed: Signed, tmp_path: Path) -> Iterator[Run]:
    """Run the client as ada in a clone of the shop, and return what it prints."""
    signed("ada")
    clone = tmp_path / "shop"
    subprocess.run(["git", "init", "--quiet", clone], check=True)
    subprocess.run(["git", "-C", clone, "remote", "add", "origin", SHOP], check=True)

    def address(url: str) -> SimpleNamespace:
        settings = Settings(database_url=database_url)
        return SimpleNamespace(url=url, app=create_app(settings).http_app(stateless_http=True))

    with serving(address) as team:
        env = os.environ | {
            "BUDDIES_SERVER": team.url,
            "BUDDIES_TOKEN": "ada-token",
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "XDG_CACHE_HOME": str(tmp_path / "cache"),
        }

        def run(*command: str, **event: object) -> str:
            given = json.dumps({"session_id": "s", "cwd": str(clone), **event})
            ran = subprocess.run([CLIENT, *command], cwd=clone, env=env, input=given, capture_output=True, text=True)
            assert ran.returncode == 0, f"{command}: {ran.stdout}{ran.stderr}"
            return ran.stdout

        yield run


def told(buddies: Run, event: str, **more: object) -> str:
    """What the client's hook puts in front of the model."""
    said = buddies("hook", hook_event_name=event, **more)
    return json.loads(said)["hookSpecificOutput"]["additionalContext"] if said else ""


def test_an_agent_is_told_what_its_teammates_say_as_theirs(buddies: Run, signed: Signed, call: Call) -> None:
    grace, linus = signed("grace"), signed("linus")

    def written(kind: str, summary: str) -> str:
        lesson = {"kind": kind, "summary": summary, "detail": "See the ledger.", "paths": ["pay.py"]}
        return call(grace, "remember", repo=SHOP, lesson=lesson)["structuredContent"]["id"]

    written("decision", "Amounts are kept in cents")
    call(linus, "confirm", id=written("pitfall", "Rounding loses a cent"))
    written("pitfall", "Nobody has checked this")
    call(grace, "claim", repo=SHOP, summary="Move the ledger to cents", paths=["pay.py"])
    call(grace, "send", repo=SHOP, to="ada", text="I renamed amount to cents.")

    turn = told(buddies, "UserPromptSubmit", prompt="Add refunds")
    edit = told(buddies, "PreToolUse", tool_name="Edit", tool_input={"file_path": "pay.py"})

    assert "Amounts are kept in cents" in turn
    assert "Move the ledger to cents" in turn
    assert "I renamed amount to cents." in turn
    assert "Rounding loses a cent" in edit and "confirmed by linus" in edit
    assert "Nobody has checked this" not in turn + edit
    # Everything here is grace's, and none of it may pass for what ada's own agent wrote.
    assert "your own user's" not in turn + edit


def test_a_person_gets_an_answer_from_every_command(buddies: Run, signed: Signed, call: Call) -> None:
    grace = signed("grace")
    lesson = {"kind": "pitfall", "summary": "Rounding loses a cent", "detail": "Use integers."}
    waiting = call(grace, "remember", repo=SHOP, lesson=lesson)["structuredContent"]["id"]
    decision = {"kind": "decision", "summary": "Amounts are kept in cents", "detail": "No floats."}
    call(grace, "remember", repo=SHOP, lesson=decision)
    call(grace, "claim", repo=SHOP, summary="Move the ledger to cents")
    call(grace, "send", repo=SHOP, to="ada", text="I renamed amount to cents.")

    assert "signed in as ada" in buddies("status")
    assert "Move the ledger to cents" in buddies("who")
    assert "Amounts are kept in cents" in buddies("decisions")
    assert "I renamed amount to cents." in buddies("inbox")
    assert "Rounding loses a cent" in buddies("pending")
    buddies("confirm", waiting)
    assert "Rounding loses a cent" not in buddies("pending")
