import hashlib
import re
import secrets

TOKEN_PREFIX = "bud_"

_SCP_LIKE = re.compile(r"^(?:[^@/]+@)?([^:/]+):(?!//)(.+)$")
_HOST = re.compile(r"^(?:[a-z][a-z0-9+.-]*://)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)(?::\d+)?/?$", re.IGNORECASE)
_URL = re.compile(r"^[a-z][a-z0-9+.-]*://(?:[^@/]+@)?([^:/]+)(?::\d+)?/(.+)$", re.IGNORECASE)


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> bytes:
    """Tokens are random and long, so a plain digest is enough to store them safely."""
    return hashlib.sha256(token.encode()).digest()


def normalize_remote(remote: str) -> str:
    """Reduce any spelling of a git remote to `host/owner/name`, so every clone maps to one repo."""
    remote = remote.strip()
    match = _URL.match(remote) or _SCP_LIKE.match(remote)
    host, path = match.groups() if match else remote.split("/", 1) if "/" in remote else (remote, "")
    path = path.strip("/").removesuffix(".git")
    if not host or not path:
        raise ValueError(f"not a git remote: {remote!r}")
    return f"{host.lower()}/{path}"


def normalize_scope(entry: str) -> str:
    """What a server can be limited to: a whole host, everything below an owner, or one repo."""
    host = _HOST.match(entry.strip())
    return host[1].lower() if host else normalize_remote(entry)


def covered(scope: list[str], remote: str) -> bool:
    """Whether a repo is in the scope, or below something that is. Without a scope every repo is.

    The client answers the same question for itself, in `scope.rs`, before it sends anything.
    """
    if not scope:
        return True
    try:
        name = normalize_remote(remote).lower() + "/"
    except ValueError:
        return False
    return any(name.startswith(f"{entry.lower()}/") for entry in scope)


def normalize_grant(repo: str) -> str:
    """What a team can be given: one repo, or with a trailing `/` every repo below an owner."""
    return normalize_remote(repo) + "/" if repo.strip().endswith("/") else normalize_remote(repo)
