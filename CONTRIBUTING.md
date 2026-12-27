# Contributing

## Layout

- `server/`: the MCP server (Python, FastMCP, Postgres).
- `client/`: the `buddies` command-line client (Rust).
- `plugin/`: the Claude Code plugin, with its marketplace entry in `.claude-plugin/`.
- `docs/`: the guide.

## Development

```sh
docker compose up -d db

cd server
uv run ruff check
uv run pytest
uv run buddies-server serve

cd ../client
cargo clippy --all-targets
cargo test
node --test tests/omp.test.js
cargo run -- status
```

`compose.yaml` runs the published image. `compose.override.yaml`, which Compose reads
too in a clone, gives the database a port on this machine for the tests and a server
started with uv.

A crate under a licence that `client/about.toml` does not accept fails the build, and
so does a server package that `server/tests/test_licences.py` does not.

## Compatibility

A team updates its server first and each developer's client later, so the server has to
go on working with the clients that are already out there. Between releases with the
same second number (0.1.5 and 0.1.6):

- Endpoints and their fields are only added. One that exists keeps its meaning too: a
  client goes on reading it the old way, and nothing fails to show it. Something new
  gets a new field.
- The MCP tools keep their names, which the client puts in what it tells an agent. The
  rest of a tool an agent reads from the server when it connects.
- A migration that was released is not edited. A change to the tables is a new file.

CI runs `server/tests/test_released_client.py` with the client of the last release. It
notices a changed meaning only where a test says what the client should tell the agent,
so add that along with what is new. To run it in `server/`, name a released client:

```sh
BUDDIES_RELEASED_CLIENT="$(command -v buddies)" uv run pytest tests/test_released_client.py
```

A change that cannot keep to this raises the second number, and its commit title says
what breaks: the titles become the release notes. A client later than 0.1.5 names itself
in the `User-Agent` of every request (`buddies/0.1.6`), so a server can tell them apart.

## Releasing

A version is released from GitHub: the Version workflow, run with `patch`,
`minor` or `major`, raises the version in `client/` and `server/`, commits and
tags it, and publishes the client for each platform and the server's image,
`ghcr.io/y11t0/buddies-server`. From a terminal:

```sh
gh workflow run version.yml -f raise=patch
```
