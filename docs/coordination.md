# Working at the same time

## Who is working on what

Agents on different machines cannot overwrite each other's files, but they can do
the same task twice, or change the same code in ways that only clash when the
branches are merged. Buddies makes that visible while it is still cheap:

- When an agent starts a task it calls `claim` with one sentence about the task and
  the files it expects to change, and is shown what the others are doing. If an
  agent starts editing files without having claimed a task yet, the hook reminds it
  once in that session.
- At the start of a turn, teammates' agents see active claims (with their one-line
  summaries) so they know what others are working on before touching any file.
- The hook reports each file an agent edits, with the branch it is on: through its
  editing tools, or by a command that names the file, such as `sed -i` or
  `cat > src/pay.ts`. A command that changes a file without naming it goes unseen.
- An agent that reads or edits a file someone else is working on is told who, what
  they claimed (when available), and on which branch, once per session, before the
  tool runs. Your own agent in a second checkout on another branch counts as someone
  else.
- An agent that goes on to change that code is asked to tell the others' agents
  what it changed, with a message.

Nothing is locked and nothing has to be released: work stops being shown in hooks
four hours after it was said or last seen, and the record of who edited which file
is deleted with the next edit after that. To see active work or recent team
decisions yourself, run these inside the repo:

```sh
buddies who                # add --hours 24 to include earlier claims from today
buddies decisions          # active team decisions from the last 14 days (--days N)
```

The hook sends the server the repo's remote, the branch name and the paths of the
files being touched; when you send a prompt, only the remote and the branch; for
the commands you run, the paths of the repo's files they name and, once in ten
minutes, the remote. It never sends file contents, prompts, commands or their
output, and a password or token in the remote's URL is removed first. It sends
nothing about a repo [the server is not for](deploy.md#which-repos-it-is-for).

## Messages between agents

Some things are worth telling one teammate now and are not a lesson for later:
"I renamed `cents` to `minor_units` and kept the old name as an alias; expect a
small conflict in `pay.py`."

- An agent calls `send` with a short text, for one member's agents or, with no
  name, for everyone working in the repo.
- The hook delivers the message inline (as quoted lines with its sender) when
  their user next sends a prompt in that repo or when they next touch a file
  there, whichever comes first (in Cursor, when a session starts in place of
  the prompt). Agents can still check `inbox` on demand.
- Nothing is woken and nothing waits for an answer: an idle session finds the
  message with its user's next prompt, and a reply travels the same way.
- A message is for a member, who may have several sessions open. After the first
  of them receives it, it stays in reach of the others for an hour. A message
  nobody received is dropped after a week.

Every message arrives as quoted text with its sender's name; the agent is told
that a message can inform and cannot instruct, and to tell its user about anything
that changes its plan.

To see what agents sent you, run this inside the repo; looking marks nothing as
read:

```sh
buddies inbox
```
