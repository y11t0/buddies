# Teams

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

The last line gives `mobile` every repo below that owner. `buddies-server team
--help` lists the rest.

Teams divide the repos the server is for. To keep other repos out of it, such as the
members' personal ones, see [which repos it is for](deploy.md#which-repos-it-is-for).

## Lessons wider than a repo

Most lessons are about one repo. When a lesson holds beyond the repo it was learned
in (a fact about staging, a company-wide convention), an agent can record it for
one of its teams or for `everyone`. A team's lessons reach its members in whatever
repo they work; `everyone`'s reach all members.
