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
- Delivery: before an agent reads or edits a file, it is given the lessons recorded
  about that file, without having to search. Works in Claude Code and Codex.
- Who is working on what: an agent says what it is about to do, the hook reports the
  files agents change, and an agent that touches the same files is told before it
  edits. `buddies who` shows the same to people.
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

On each developer's machine, install the client and sign in with that member's
token. `login` asks for the token; add `--server URL` when the server is not on
this machine.

```sh
cargo install --path client
buddies login
```

Then connect the agents you use:

```sh
buddies setup claude
buddies setup codex
```

`setup` registers the server with the agent over MCP and adds a hook to the agent's
own settings. Codex asks you to review a new hook once (type `/hooks`), and its MCP
connection reads the token from the `BUDDIES_TOKEN` environment variable.

Any other MCP client works with the URL `http://localhost:8090/mcp` and the header
`Authorization: Bearer <token>`.

## How lessons reach an agent

An agent can call `search` at any time, but it has to think of it. The hook does not
wait for that. Just before the agent reads or edits a file, the hook asks the server
for the lessons that name that file or a folder above it, and the agent gets them
together with the file.

- A session is given each lesson once, at most three at a time.
- Lessons arrive marked as notes from teammates, not instructions, each with its id,
  so an agent that finds one wrong can record the correction that replaces it.
- The hook never holds the agent up. When the server is slow or down it gives up
  quietly within two seconds and leaves the server alone for a couple of minutes.

Codex reads files through shell commands, which do not say which file they are
about, so in Codex lessons arrive when it edits a file. Cursor and other clients
can use the MCP tools; hook delivery for them is not there yet.

## Who is working on what

Agents on different machines cannot overwrite each other's files, but they can do
the same task twice, or change the same code in ways that only clash when the
branches are merged. Buddies makes that visible while it is still cheap:

- When an agent starts a task it calls `claim` with one sentence about the task and
  the files it expects to change, and is shown what the others are doing.
- The hook reports each file an agent edits, with the branch it is on.
- An agent that reads or edits a file someone else is working on is told who, what
  and on which branch, once per session, before the tool runs. Your own agent in a
  second checkout on another branch counts as someone else.

Nothing is locked and nothing has to be released: work stops being shown four hours
after it was said or last seen. To see it yourself, run this inside the repo:

```sh
buddies who
```

The hook sends the server the repo's remote, the branch name and the paths of the
files being touched. It never sends file contents or prompts.

## Teams

One server can serve several teams. A repo that no team was given is open to every
member. Once a repo is given to a team, only the teams it was given to can search
and record its lessons and see who is working in it, so a repo given to two teams
is memory they share.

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
