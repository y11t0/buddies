# Contributing

Report a bug or suggest something in an [issue](https://github.com/y11t0/buddies/issues).
A change comes as a pull request to `main`. Before a large one, open an issue, so that
we can agree on it first.

## Layout

- `server/`: the MCP server (Python, FastMCP, Postgres).
- `client/`: the `buddies` command-line client, which is also the hook that agents run
  (Rust).
- `plugin/`: the Claude Code plugin, with its marketplace entry in `.claude-plugin/`.
- `docs/`: the guide, which the website shows too.

## Development

You need Docker, [uv](https://docs.astral.sh/uv/), Rust 1.89 or later and, for one test
of the client, Node 22.7 or later.

The server's tests need the database:

```sh
docker compose up -d db
cd server
uv run ruff check
uv run pytest
```

The client's tests need nothing else running:

```sh
cd client
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test
node --test tests/omp.test.js
```

To try a change, start the server from `server/`, and in another terminal add yourself
as a member, which prints your token:

```sh
uv run buddies-server serve
uv run buddies-server member add ada
```

Then run the client from `client/`. With these two variables it leaves alone the server
you may be signed in to:

```sh
export BUDDIES_SERVER=http://127.0.0.1:8090
export BUDDIES_TOKEN=<the token>
cargo run -- status
```

`compose.yaml` runs the published image. `compose.override.yaml`, which Compose reads
too in a clone, gives the database a port on this machine for the tests and a server
started with uv.

## Pull requests

- CI runs the checks above, the server's tests on each supported Postgres, and a build of
  the image. All of it has to pass.
- A change in behaviour comes with a test, and with the change to `docs/` if the guide
  says otherwise.
- The titles of the commits become the release notes, so a title says what changes for
  whoever uses Buddies.
- A crate under a licence that `client/about.toml` does not accept fails the build, and
  so does a server package that `server/tests/test_licences.py` does not.

## Adding an agent

`buddies setup <agent>` connects an agent, which then runs `buddies hook`:

- `client/src/setup.rs` puts the hook and the MCP server in the agent's own settings.
- `client/src/hook/event.rs` reads what the agent passes to the hook, and gives the
  answer the form the agent takes.
- An agent that runs no commands as hooks gets a small module that passes its events on,
  as `client/src/setup/omp.js` does for omp. What to say, and when, stays in the hook.
- `docs/getting-started.md` says how to connect it, and `docs/lessons.md` how it differs
  from the others.

The hook never gets in the agent's way: whatever fails, it ends quietly. Say in the pull
request which version of the agent you tried it in, and what you could not try.

## Compatibility

A team updates its server first and each developer's client later, so the server has to
go on working with the clients that are already out there. Between releases with the
same second number (0.1.5 and 0.1.6):

- Endpoints and their fields are only added. One that exists keeps its meaning too: a
  client goes on reading it the old way, without an error. Something new gets a new
  field.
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
what breaks. A client later than 0.1.5 names itself in the `User-Agent` of every request
(`buddies/0.1.6`), so a server can tell them apart.

## Releasing

Maintainers release a version from GitHub: the Version workflow, run with `patch`,
`minor` or `major`, raises the version in `client/` and `server/`, commits and
tags it, and publishes the client for each platform and the server's image,
`ghcr.io/y11t0/buddies-server`. From a terminal:

```sh
gh workflow run version.yml -f raise=patch
```
