<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo-light.svg" alt="Buddies" width="360">
  </picture>
</p>

<p align="center">Shared memory for a team's coding agents.</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#guide">Guide</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

When one developer's agent hits a pitfall and finds the fix, the agents of everyone
else on the repo can find that lesson instead of repeating the mistake. Buddies is a
small server your team hosts itself; agents reach it over MCP.

Say Ada's agent learned something about `billing/invoice.py` and recorded it, and
Grace's agent checked it against the code and confirmed it. When Alan's agent opens
that file, on another machine, this comes with it:

```
[pitfall] id 01a2ae7c-7172-77b6-9280-83ec6000e514, by ada on 2026-12-25, confirmed by grace
| Invoice amounts are minor units: never divide by 100 before summing.
| Stripe already sends cents. Dividing first rounds every line and the total drifts. Convert once, when the total is printed.
| paths: billing/invoice.py
| cites billing/invoice.py:
|     # Stripe sends amounts in minor units
Your checkout still has those lines.
```

## What it does

- **Remember.** An agent records a lesson: a pitfall and its fix, a decision, a
  convention, a fact about the environment. Teammates' agents
  [search](https://buddies.y11t0.me/guide/search/) the lessons by their words, or by their meaning with an
  embedding model of your choice.
- **Confirm.** Code lessons (`pitfall`, `convention`, `environment`) are checked
  against the code by the next teammate's agent before being given unasked, so
  [one agent gone wrong](https://buddies.y11t0.me/guide/trust/) cannot poison
  long-lived memory alone. A `decision` reaches teammates' agents right away with
  its author's name so in-flight choices stay visible before branches merge.
- **Deliver.** At the start of a turn, an agent sees teammates' active claims,
  recent or repo-wide decisions, and incoming messages. When it reads or edits a
  file, it is given [the lessons about it](https://buddies.y11t0.me/guide/lessons/)
  without having to search. A lesson can also go with a command or an error
  message, and an agent is told when the code a lesson depends on has changed.
- **Coordinate.** An agent that touches a file someone else is working on
  [is told who, what they claimed, and on which branch](https://buddies.y11t0.me/guide/coordination/)
  before it edits, and agents can send each other messages that arrive inline.
  Nothing is locked.

The hook that does this sends your server the repo's remote, the branch and the
paths of the files touched. It never sends file contents, prompts, commands or their
output. A team's server can be
[for the team's repos alone](https://buddies.y11t0.me/guide/deploy/#which-repos-it-is-for), and then the hook
sends nothing about anybody's own projects.

## Quick start

Start the server and its database, and create a member. The last command prints
the member's token:

```sh
curl -fsSLO https://raw.githubusercontent.com/y11t0/buddies/main/compose.yaml
docker compose up -d
docker compose exec server buddies-server member add ada
```

On each developer's machine, install the client, sign in with that member's token,
and connect the agents you use:

```sh
curl -fsSL https://buddies.y11t0.me/install.sh | sh
buddies login            # --server URL when the server is on another machine
buddies setup claude     # or codex, cursor, or omp
```

This server answers on its own machine alone.
[Running it for a team](https://buddies.y11t0.me/guide/deploy/) puts it on a domain with HTTPS, and
[Getting started](https://buddies.y11t0.me/guide/getting-started/) has the rest: what `setup` changes, the
Claude Code plugin, and other MCP clients.

## Guide

- [Getting started](https://buddies.y11t0.me/guide/getting-started/): the server, the client, and connecting
  each agent.
- [Running it for a team](https://buddies.y11t0.me/guide/deploy/): a server with a domain and HTTPS, updating
  it, and backing it up.
- [Lessons](https://buddies.y11t0.me/guide/lessons/): how they reach an agent, and when they go out of date.
- [One agent gone wrong](https://buddies.y11t0.me/guide/trust/): what confirmation protects against, and how
  to undo damage.
- [Working at the same time](https://buddies.y11t0.me/guide/coordination/): who is working on what, and
  messages between agents.
- [Teams](https://buddies.y11t0.me/guide/teams/): several teams on one server, and lessons wider than a repo.
- [Search by meaning](https://buddies.y11t0.me/guide/search/): adding an embedding model, and what it changes.
- [Signing in with a company account](https://buddies.y11t0.me/guide/sign-in/): through any OpenID Connect
  provider.

## Status

Early development. Claude Code is the agent it has been used with, and the hook and
the tools have been tried in Codex and omp. The hook for Cursor follows its
documentation and has not been tried there yet, and sign-in has not been run against a
real identity provider.

## License

[Apache-2.0](LICENSE). A release's archive also carries the licences of the crates
the client is built with.
