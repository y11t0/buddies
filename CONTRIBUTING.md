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
cargo run -- status
```

`compose.yaml` runs the published image. `compose.override.yaml`, which Compose reads
too in a clone, gives the database a port on this machine for the tests and a server
started with uv.

A crate under a licence that `client/about.toml` does not accept fails the build, and
so does a server package that `server/tests/test_licences.py` does not.

## Releasing

A version is released from GitHub: the Version workflow, run with `patch`,
`minor` or `major`, raises the version in `client/` and `server/`, commits and
tags it, and publishes the client for each platform and the server's image,
`ghcr.io/y11t0/buddies-server`. From a terminal:

```sh
gh workflow run version.yml -f raise=patch
```
