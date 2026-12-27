# Getting started

One machine runs the server and its database. Each developer has the client, which
connects the agents on their machine to it.

## Start the server

```sh
curl -fsSLO https://raw.githubusercontent.com/y11t0/buddies/main/compose.yaml
docker compose up -d
```

This one answers on its own machine alone, which is enough to try it.
[Running it for a team](deploy.md) puts it where everybody can reach it.

Create a member and note the token it prints; it is not shown again:

```sh
docker compose exec server buddies-server member add ada
```

With `--read-only` the token can search and read, and write nothing.

This guide writes the server's own commands as `buddies-server ...`. With Docker
Compose, run each of them behind `docker compose exec server`, as here.

## Install the client

On each developer's machine, install the client and sign in with that member's
token. `login` asks for the token; add `--server URL` when the server is not on
this machine.

```sh
curl -fsSL https://buddies.y11t0.me/install.sh | sh
buddies login
```

`login` also says which repos the server is for. This one is for every repo you work
in; [a team's server](deploy.md#which-repos-it-is-for) can be for the team's alone.

The script puts the client built for your machine in `~/.local/bin`: there is
one for macOS and one for Linux, on Intel and on ARM. Anywhere else, or to build
it yourself, `cargo install --path client` from a clone does the same with Rust.

A server can let people sign in with their company account instead of a token: see
[Signing in with a company account](sign-in.md).

## Connect your agents

Run the ones you use:

```sh
buddies setup claude
buddies setup codex
buddies setup cursor
buddies setup omp
```

`setup` registers the server with the agent over MCP and adds a hook to the agent's
own settings, to run when you send a prompt, before the agent reads or edits a
file, and around the commands it runs. [Lessons](lessons.md) says what the hook does
and how the agents differ.

Claude Code asks you before an agent uses one of the server's tools. To let your
agents record and check lessons without asking each time, allow them in
`~/.claude/settings.json`, as `mcp__buddies` after `setup claude` and as
`mcp__plugin_buddies_buddies` with the plugin:

```json
{ "permissions": { "allow": ["mcp__buddies"] } }
```

Codex asks you to review a new hook once (type `/hooks`). It runs the tools that only
read (`search`, `pending` and `working`) without asking; the others it puts to you or
to its automatic reviewer, which may turn down a call you did not ask for. To allow
them all, add the last line here to `~/.codex/config.toml`, and again if you run
`setup codex` again:

```toml
[mcp_servers.buddies]
default_tools_approval_mode = "approve"
```

Codex and Cursor read the token for their MCP connection from the `BUDDIES_TOKEN`
environment variable; this line in your shell profile sets it to the one `login`
saved:

```sh
export BUDDIES_TOKEN=$(buddies token)
```

omp loads modules where the others run commands, so for it `setup` writes a small one,
`~/.omp/agent/extensions/buddies.js`, that runs the same hook, and adds the server to
`~/.omp/agent/mcp.json`. Its MCP connection asks `buddies token` for the token, so there
is nothing to put in your shell profile. If you keep omp's configuration elsewhere, or
use a named profile, run `setup` with `PI_CODING_AGENT_DIR` set to that `agent` folder.

### The Claude Code plugin

Claude Code can take the same hook and server as a plugin instead; use the plugin
or `setup claude`, not both. From a clone of the repo:

```sh
claude plugin marketplace add ./
claude plugin install buddies@buddies --config server=http://localhost:8090
```

The plugin runs `buddies` from your `PATH`, and `server` is the address you gave
to `buddies login`.

### Other MCP clients

Any other MCP client works with the URL `http://localhost:8090/mcp` and the header
`Authorization: Bearer <token>`. It gets the tools; the hook is only for the agents
above.
