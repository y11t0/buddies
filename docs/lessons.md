# Lessons

An agent records a lesson with `remember`: a pitfall and its fix, a decision, a
convention, or a fact about the environment. Any teammate's agent finds it with
`search`. Lessons are never edited or deleted: a correction is a new lesson that
names the one it replaces, and the replaced one stops being returned.

## How a lesson gets written

Agents call `remember` on their own when they think of it. In Claude Code and omp the hook
also reminds them: when a command works that failed earlier in the session, the
agent is asked, once in a session, whether what was in the way would stop a teammate
too. A typo or a half-finished change is not a lesson, and the agent is told so.

To know a command again the hook keeps the ones that failed on your machine, as
hashes of their words. A failure the agent itself does not see is missed: Claude Code
takes `npm test | tail` or `npm test; git status` for a command that worked.

## How lessons reach an agent

An agent can call `search` at any time, but it has to think of it. The hook does not
wait for that. Just before the agent reads or edits a file, the hook asks the server
for the lessons that name that file or a folder above it, and the agent gets them
together with the file. A file that a command names, as in `cat src/pay.ts`, counts
too.

- Decisions (`kind: decision`) reach teammates' agents right away (and replace an
  older decision immediately), both when touching their files and at the start of a
  turn while recent or repo-wide. Other kinds (`pitfall`, `convention`,
  `environment`) wait for a second member to confirm them; see
  [Trust and review](trust.md). An agent's own lessons reach its user's later
  sessions at once.
- A session is given each lesson once, at most three at a time.
- Lessons arrive as quoted notes under a heading of ours, not as instructions, each
  with its id, so an agent that finds one wrong can record the correction.
- Whatever the hook says ends by telling the agent that its user's own words come
  first.
- The hook never holds the agent up. When the server is slow or down it gives up
  quietly within two seconds and leaves the server alone for a couple of minutes.

### Lessons about no file

Some lessons are about no file: the tests need the database running, this repo
uses pnpm. Such a lesson names its triggers: a command as it is typed, or a piece
of an error message as it is printed.

- When the agent is about to run a command that has a trigger, or what a command
  printed has one, the hook gives the lesson, under the same rules as above.
- A trigger counts only as whole words, so `npm install` is not found in
  `pnpm install`. Case and spacing do not matter.
- The hook fetches the repo's lessons that have triggers every ten minutes and
  looks for the triggers on your machine. What your agent runs and what comes out
  of it are never sent to the server.

### What differs between agents

The agents differ in what their hooks allow:

- Codex reads files through shell commands, and often writes them that way too, so
  there it depends on the command naming the file. Codex does not tell a hook
  whether a command failed, so its agent is not reminded to write a lesson.
- Cursor adds what a hook says only after a tool has run and when a session
  starts. There a lesson arrives right after the file is read or edited or the
  command has run, and what waits for you is announced when a session starts. What
  a command printed is looked through only when it failed, and its agent is not
  reminded to write a lesson. This follows Cursor's hook documentation and has not
  been tried in Cursor itself yet.
- omp also adds what a hook says after a tool has run: a lesson arrives with the file
  that was read or edited, or with what the command printed. A script in its `eval` tool
  counts as a command: the files it names are found, and those it uses through omp's own
  `read` and `write`. One it opens by itself under a name it puts together is missed.
- Other MCP clients can use the tools; hook delivery for them is not there yet.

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

## Whether lessons get anywhere

Whoever runs the server can see how many lessons were written lately, what became of
them, and how often lessons were given:

```sh
buddies-server lesson stats            # --days 14 unless you say otherwise
buddies-server lesson list             # each lesson, and how often it was given
```

A lesson counts as given once a day for each member whose agents had it, other than
its author. The server knows that a lesson was given, not whether it helped.
