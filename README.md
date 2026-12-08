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
- Teams: a repo can be given to one or more teams, and only their members can use
  its memory.
- Wider lessons: one that holds beyond a repo can be recorded for a team or for
  everyone, and is found from any repo.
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

## Teams

One server can serve several teams. A repo that no team was given is open to every
member. Once a repo is given to a team, only the teams it was given to can search
and record its lessons, so a repo given to two teams is memory they share.

```sh
buddies-server team add backend
buddies-server team add mobile
buddies-server team join backend ada
buddies-server team grant backend github.com/acme/api
buddies-server team grant backend github.com/acme/sdk
buddies-server team grant mobile github.com/acme/sdk
buddies-server team grant mobile github.com/acme-mobile/
```

The last line gives `mobile` every repo below that owner. Run these the way
`member add` is run above; `buddies-server team --help` lists the rest.

Most lessons are about one repo. When a lesson holds beyond the repo it was learned
in (a fact about staging, a company-wide convention), an agent can record it for
one of its teams or for `everyone`. A team's lessons reach its members in whatever
repo they work; `everyone`'s reach all members.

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
