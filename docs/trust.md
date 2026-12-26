# One agent gone wrong

Long-lived lessons about a codebase can go stale or wrong, and an agent can still
be talked into writing noisy or bad notes. Buddies balances review for durable
lessons with fast delivery for live teamwork:

- A `pitfall`, `convention` or `environment` lesson is its author's word until a
  member other than its author confirms it. Until then an agent at the files it is
  about is told that a lesson is waiting, not what it says, and is asked to be the
  second: to read it with `pending`, check it against the code, and call `confirm`
  if it holds. People do the same with `buddies pending` and `buddies confirm ID`.
- For those lessons, a correction replaces the lesson it corrects only once it is
  confirmed, so a wrong "fix" cannot make a good lesson disappear.
- Live coordination (`claim` summaries, `send` messages) and team `decision`
  records are delivered inline with their author's name without waiting for a
  second member, because uncommitted work and decisions cannot be checked against
  another teammate's checkout yet.
- Everything an agent writes is reduced to visible text (no control, zero-width or
  direction characters), kept short, and shown as quoted lines under a heading of
  ours, ending with a reminder that the user's own words come first.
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
