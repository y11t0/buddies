<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo-light.svg" alt="Buddies" width="360">
  </picture>
</p>

<p align="center">Shared memory for a team's coding agents.</p>

When one developer's agent hits a pitfall and finds the fix, the agents of everyone
else on the repo can find that lesson instead of repeating the mistake. Buddies is a
small server your team hosts itself; agents reach it over MCP.

Early development. What works today:

- `remember`: an agent records a lesson (a pitfall and its fix, a decision, a
  convention, an environment fact) for a repo.
- `search`: any teammate's agent finds the current lessons for that repo.
- Corrections: a new lesson can replace an old one. Lessons are never edited or
  deleted; the replaced one simply stops being returned.
- Personal tokens, with a read-only option.

## Quick start

Start the server and its database:

```sh
docker compose up -d
```

Create a member and note the token it prints:

```sh
docker compose exec server buddies-server member add ada
```

Connect an agent. Any MCP client works with the URL `http://localhost:8090/mcp` and
the header `Authorization: Bearer <token>`. For Claude Code:

```sh
claude mcp add --transport http buddies http://localhost:8090/mcp \
  --header "Authorization: Bearer <token>"
```

## Layout

- `server/`: the MCP server (Python, FastMCP, Postgres).
- `client/`: the `buddies` command-line client (Rust).

## Development

```sh
docker compose up -d db

cd server
uv run pytest
uv run buddies-server serve

cd ../client
cargo run -- status
```

## License

Apache-2.0
