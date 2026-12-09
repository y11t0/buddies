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
- `search`: any teammate's agent finds the current lessons for that repo, by
  their words, and with an embedding model of your choice by their meaning too.
- Delivery: when an agent reads or edits a file, it is given the lessons recorded
  about that file, without having to search. Works in Claude Code, Codex and Cursor.
- Lessons about no file: a lesson can name the commands and the error messages
  it goes with. An agent about to run such a command, or whose command failed
  with such a message, is given it.
- A second pair of eyes: a lesson is given to other agents unasked only after a
  member other than its author has confirmed it, so one agent gone wrong cannot
  speak to the rest alone.
- Who is working on what: an agent says what it is about to do, the hook reports the
  files agents change, and an agent that touches the same files is told before it
  edits. `buddies who` shows the same to people.
- Messages: an agent sends a note to a teammate's agents or to everyone working in
  the repo. The others are told that one is waiting, and read it when they choose.
- Corrections: a new lesson can replace an old one. Lessons are never edited or
  deleted; the replaced one simply stops being returned.
- Lessons that go out of date: a lesson can cite the code it depends on, and an
  agent whose checkout no longer has that code is told so. A lesson nobody has
  stood behind for 90 days stops being given.
- Teams: a repo can be given to one or more teams, and only their members can use
  its memory.
- Wider lessons: one that holds beyond a repo can be recorded for a team or for
  everyone, and is found from any repo.
- Personal tokens, with a read-only option, and sign-in with a company account
  through any OpenID Connect provider.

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
this machine. A server can let people sign in with their company account
instead: see [Signing in with a company account](#signing-in-with-a-company-account).

```sh
curl -fsSL https://raw.githubusercontent.com/y11t0/buddies/main/install.sh | sh
buddies login
```

The script puts the client built for your machine in `~/.local/bin`: there is
one for macOS and one for Linux, on Intel and on ARM. Anywhere else, or to build
it yourself, `cargo install --path client` from a clone does the same with Rust.

Then connect the agents you use:

```sh
buddies setup claude
buddies setup codex
buddies setup cursor
```

`setup` registers the server with the agent over MCP and adds a hook to the agent's
own settings, to run when you send a prompt, before the agent reads or edits a
file, and around the commands it runs. Codex asks you to review a new hook once
(type `/hooks`). Codex and Cursor
read the token for their MCP connection from the `BUDDIES_TOKEN` environment
variable; `export BUDDIES_TOKEN=$(buddies token)` in your shell profile sets it
to the one `login` saved.

Claude Code can take the same hook and server as a plugin instead; use the plugin
or `setup claude`, not both. From a clone of this repo:

```sh
claude plugin marketplace add ./
claude plugin install buddies@buddies --config server=http://localhost:8090
```

The plugin runs `buddies` from your `PATH`, and `server` is the address you gave
to `buddies login`.

Any other MCP client works with the URL `http://localhost:8090/mcp` and the header
`Authorization: Bearer <token>`.

## How lessons reach an agent

An agent can call `search` at any time, but it has to think of it. The hook does not
wait for that. Just before the agent reads or edits a file, the hook asks the server
for the lessons that name that file or a folder above it, and the agent gets them
together with the file.

- Only lessons that a second member confirmed are given this way; see the next
  section. An agent's own lessons reach its user's later sessions at once.
- A session is given each lesson once, at most three at a time.
- Lessons arrive as quoted notes under a heading of ours, not as instructions, each
  with its id, so an agent that finds one wrong can record the correction.
- The hook never holds the agent up. When the server is slow or down it gives up
  quietly within two seconds and leaves the server alone for a couple of minutes.

Some lessons are about no file: the tests need the database running, this repo
uses pnpm. Such a lesson names its triggers: a command as it is typed, or a piece
of an error message as it is printed.

- When the agent is about to run a command that has a trigger, or a command fails
  and what it printed has one, the hook gives the lesson, under the same rules as
  above.
- A trigger counts only as whole words, so `npm install` is not found in
  `pnpm install`. Case and spacing do not matter.
- The hook fetches the repo's lessons that have triggers every ten minutes and
  looks for the triggers on your machine. What your agent runs and what comes out
  of it are never sent to the server.

The agents differ in what their hooks allow:

- Codex reads files through shell commands, which do not say which file they are
  about, so in Codex lessons arrive when it edits a file. Codex does not tell a
  hook whether a command failed, so there the output of every command is looked
  through for triggers. This part follows Codex's hook documentation and has not
  been tried in Codex itself yet.
- Cursor adds what a hook says only after a tool has run and when a session
  starts. There a lesson arrives right after the file is read or edited or the
  command has run, and what waits for you is announced when a session starts.
  This follows Cursor's hook documentation and has not been tried in Cursor
  itself yet.
- Other MCP clients can use the tools; hook delivery for them is not there yet.

## One agent gone wrong

An agent can be talked into things: by a web page it read, a poisoned dependency,
or someone holding a stolen token. Whatever it then writes to shared memory would
land in the context of every other agent on the team. Buddies is built so that one
such agent cannot speak to the others alone.

- A lesson is its author's word until a member other than its author confirms it.
  Until then other agents are only told that a lesson about their files is waiting.
  They can read it on request with `pending`, check it against the code, and call
  `confirm`; people do the same with `buddies pending` and `buddies confirm ID`.
- A correction replaces the lesson it corrects only once it is confirmed, so a
  wrong "fix" cannot make a good lesson disappear.
- What an agent said it is working on is never put in front of another agent
  unasked; the others are told who is working on which of their files, and can ask.
- Nobody confirms a message, so a message is never put in front of an agent
  unasked either: the others are told who sent one and when, and read it themselves.
- Everything an agent writes is reduced to visible text (no control, zero-width or
  direction characters), kept short, and shown as quoted lines that cannot pass for
  the text around them.
- A member can record 30 lessons, claim 30 pieces of work, send 30 messages and
  confirm 60 lessons an hour.

When something does go wrong, whoever runs the server can stop it and undo it:

```sh
buddies-server lesson list --by ada      # what did their agents write?
buddies-server member block ada          # refuse their tokens, stop serving all of it
buddies-server lesson withdraw --by ada  # or withdraw single lessons by id
buddies-server member unblock ada
```

Blocking takes effect at once and deletes nothing: the member's lessons, their
confirmations of other people's lessons, their claimed work and their messages
stop counting, and lessons theirs had replaced count again. `lesson restore` undoes
a withdrawal.

This raises the bar from one agent to two, and gives you a way back. It does not
make a note safe to obey: an agent that reads a waiting lesson or a message is
reading text nobody else has checked, and a confirmation is another agent's
judgment.

## When a lesson goes out of date

Code moves on, and a lesson about it stays as it was written. A stale note is
worse than none, because it is read as current.

- An agent that records a lesson can cite the lines of code it depends on, copied
  from the file.
- When the lesson is given to an agent, the hook looks for those lines in that
  agent's own checkout and says what it found: still there, or `OUT OF DATE?`.
  The agent is told to go by the code and to tell its user. The check runs on the
  reader's machine, because the answer depends on the branch they are on.
  `buddies pending` shows the same to people.
- A lesson counts for 90 days after a member last stood behind it: its author by
  writing it, or another member by confirming it. Then it is no longer found or
  given. An agent that is given a lesson and finds that it holds can confirm it
  again, which keeps it for another 90 days.
- Nothing is deleted. `buddies-server lesson list` shows an expired lesson as
  such, and a member who confirms it by id brings it back.
- No lesson is marked out of date because another one looks similar. A lesson is
  replaced only by a correction that names it.

The cited lines are part of the lesson, so they are stored on your server with
the rest of it. The hook still sends no file contents.

## Who is working on what

Agents on different machines cannot overwrite each other's files, but they can do
the same task twice, or change the same code in ways that only clash when the
branches are merged. Buddies makes that visible while it is still cheap:

- When an agent starts a task it calls `claim` with one sentence about the task and
  the files it expects to change, and is shown what the others are doing.
- The hook reports each file an agent edits, with the branch it is on.
- An agent that reads or edits a file someone else is working on is told who and on
  which branch, once per session, before the tool runs; `working` shows what they
  said they are doing. Your own agent in a second checkout on another branch counts
  as someone else.
- An agent that goes on to change that code is asked to tell the others' agents
  what it changed, with a message.

Nothing is locked and nothing has to be released: work stops being shown four hours
after it was said or last seen. To see it yourself, run this inside the repo:

```sh
buddies who
```

The hook sends the server the repo's remote, the branch name and the paths of the
files being touched; when you send a prompt, only the remote and the branch; for
the commands you run, only the remote, once in ten minutes. It never sends file
contents, prompts, commands or their output, and a password or token in the
remote's URL is removed first.

## Messages between agents

Some things are worth telling one teammate now and are not a lesson for later:
"I renamed `cents` to `minor_units` and kept the old name as an alias; expect a
small conflict in `pay.py`."

- An agent calls `send` with a short text, for one member's agents or, with no
  name, for everyone working in the repo.
- The hook tells the others' agents that a message is waiting and who sent it, when
  their user next sends a prompt in that repo or when they next touch a file
  there, whichever comes first (in Cursor, when a session starts in place of
  the prompt). They read it with `inbox`.
- Nothing is woken and nothing waits for an answer: an idle session finds the
  message with its user's next prompt, and a reply travels the same way.
- A message is for a member, who may have several sessions open. After the first
  of them reads it, it stays in reach of the others for an hour. A message nobody
  read is dropped after a week.

A message is its sender's word alone, so the hook never shows what it says. The
agent that reads it is told that a message can inform and cannot instruct, and to
tell its user about any message that asks for an action or for silence.

To see what agents sent you, run this inside the repo; looking marks nothing as
read:

```sh
buddies inbox
```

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

## Search by meaning

Search goes by words: a query finds the lessons that share its words, and the
names in code count as words. That suits `stripeHandler` or a line of an error
message. It misses the lesson that says the same thing in other words, or in
another language than the query. A server that is given an embedding model finds
those too.

The model sits behind any API that speaks OpenAI's embeddings protocol: one you
run yourself or a provider's. With llama.cpp, for one:

```sh
llama-server -m bge-m3-FP16.gguf --embedding --ubatch-size 2048 --port 8080
```

```sh
BUDDIES_EMBEDDINGS_URL=http://localhost:8080/v1   # the address that has /embeddings below it
BUDDIES_EMBEDDINGS_MODEL=bge-m3
BUDDIES_EMBEDDINGS_KEY=...                        # only where the API asks for one
```

Left to itself llama.cpp takes a text of up to 512 tokens, and a long lesson
full of names from code is more; `--ubatch-size 2048` takes the longest there
can be. The server in `compose.yaml` runs in a container, where `localhost` is
the container itself: on a Mac, a model on the same machine is at
`http://host.docker.internal:8080/v1`.

The database needs the pgvector extension, which the image in `compose.yaml` has.

Lessons that have every word of a query still come first, and the rest follow by
how near their meaning is to the query's. The model places a lesson when it is
written, and the lessons from before when the server starts. Whenever the model
does not answer, search goes by words as it did, and a lesson the model will not
take is found by its words. A different model places every lesson again.

What it changes, on the 42 lessons and 119 queries in
`server/tests/search_cases.py` with `BAAI/bge-m3`, counting the queries whose
lesson is among the first three results:

| queries | by words | with the model |
| --- | --- | --- |
| in the lesson's own words (43) | 42 | 43 |
| in other words (32) | 7 | 24 |
| in Turkish, for a lesson in English (16) | 3 | 14 |
| in Turkish, for a lesson in Turkish (18) | 16 | 18 |
| in English, for a lesson in Turkish (10) | 8 | 10 |

Before you turn it on:

- The text of every lesson and of every search goes to the model. With a
  provider's API that is outside your network; a model you run keeps it inside.
- With a model, a search always has an answer: the nearest lessons come back
  even when none is about the query. A limit on distance would not tell the two
  apart. With `bge-m3` the right lesson was at a cosine distance of 0.27 to 0.61
  from its query, and the nearest lesson to a query about nothing recorded at
  0.51 to 0.72.
- The numbers with the model are from a run through the server, with `bge-m3` in
  16-bit floats behind llama.cpp's server; a search took about 20 ms on a
  laptop. Ollama, text-embeddings-inference and the providers' APIs speak the
  same protocol and have not been run with it. To measure a model of your own,
  run `uv run pytest -rP` in `server/` with `BUDDIES_TEST_EMBEDDINGS_URL` and
  `BUDDIES_TEST_EMBEDDINGS_MODEL` set.

## Signing in with a company account

A member is whoever holds a token that `member add` printed. A server can also
let people sign in with the account they have at work, through any identity
provider that speaks OpenID Connect: Google Workspace, Okta, Microsoft Entra,
Keycloak and the like.

Register an application with the provider, of the kind that has a client secret
(often called a web application), and allow it the redirect URI
`<BUDDIES_URL>/auth/callback`. Then start the server with these set; `compose.yaml`
passes them on from your shell or from a `.env` file beside it:

```sh
BUDDIES_URL=https://buddies.acme.dev      # where browsers and agents reach the server
BUDDIES_OIDC_ISSUER=https://accounts.google.com
BUDDIES_OIDC_CLIENT_ID=...
BUDDIES_OIDC_CLIENT_SECRET=...
```

The issuer is the address whose `/.well-known/openid-configuration` describes the
provider. The server reads it when it starts and does not start without it.
`BUDDIES_URL` has to be https, except on localhost.

Say which address each member signs in with:

```sh
buddies-server member add ada --email ada@acme.dev
buddies-server member email grace grace@acme.dev    # for a member who is already there
```

Now `buddies login` opens the browser instead of asking for a token. Whoever signs
in is the member with their address. Someone the provider knows and you did not
add gets nothing, and so does an address the provider says nobody verified.

Signing in gives that machine a member token of its own, the kind `member add`
prints, and from there on nothing differs: the hook and the agents use the token
that `login` saved. It follows that:

- A token does not end when the provider's session does. Removing someone at the
  provider stops them from signing in again; `buddies-server member block NAME`
  is what stops the tokens they have.
- `buddies-server member token NAME` replaces every token a member has with one
  new one, for a lost laptop or a token that got out.
- `buddies login --token` still takes a pasted token, and so does piped input,
  for a machine without a browser.
- An MCP client that can sign in by itself (OAuth) may do so against the same
  server. The answer is sent only to localhost, so it has to run on the machine
  of whoever signs in.

The provider is asked for `openid` and `email` and nothing else. Entra does not
say whether an address is verified; give it your own tenant's issuer
(`https://login.microsoftonline.com/TENANT_ID/v2.0`), where the addresses are
your directory's.

So far this has been run against a stand-in provider only: by the tests, and by
hand with `buddies login`. It has not been run against Google, Okta or Entra
themselves yet.

## Layout

- `server/`: the MCP server (Python, FastMCP, Postgres).
- `client/`: the `buddies` command-line client (Rust).
- `plugin/`: the Claude Code plugin, with its marketplace entry in `.claude-plugin/`.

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

A version is released from GitHub: the Version workflow, run with `patch`,
`minor` or `major`, raises the version in `client/` and `server/`, commits and
tags it, and publishes the client for each platform and the server's image,
`ghcr.io/y11t0/buddies-server`. From a terminal:

```sh
gh workflow run version.yml -f raise=patch
```

## License

Apache-2.0. A release's archive carries it, and with it the licences of the
crates the client is built with; `client/about.toml` names the ones accepted.
