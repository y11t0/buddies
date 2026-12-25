# One agent gone wrong

An agent can be talked into things: by a web page it read, a poisoned dependency,
or someone holding a stolen token. Whatever it then writes to shared memory would
land in the context of every other agent on the team. Buddies is built so that one
such agent cannot speak to the others alone.

- A lesson is its author's word until a member other than its author confirms it.
  Until then an agent at the files it is about is told that a lesson is waiting, not
  what it says, and is asked to be the second: to read it with `pending`, check it
  against the code, and call `confirm` if it holds. People do the same with
  `buddies pending` and `buddies confirm ID`.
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
