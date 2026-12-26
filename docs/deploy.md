# Running it for a team

A team needs one server that everybody's machine can reach. Any small Linux
machine with Docker will do: the server is one container and keeps everything in
Postgres. Each member's token travels with every request, so the server belongs
behind HTTPS.

## On a machine of your own

You need a domain name that points at the machine, and ports 80 and 443 open to
whoever is to reach it. The certificate comes from Let's Encrypt, which has to
reach port 80 or 443 from the internet to issue it.

```sh
mkdir buddies && cd buddies
curl -fsSLO https://raw.githubusercontent.com/y11t0/buddies/main/compose.yaml
cat > .env <<EOF
COMPOSE_PROFILES=https
BUDDIES_DOMAIN=buddies.acme.dev
BUDDIES_REPOS=github.com/acme
EOF
docker compose up -d
```

`https://buddies.acme.dev/health` answers `"status": "ok"` once it is up. Create the
members, and send each the token it prints:

```sh
docker compose exec server buddies-server member add ada
```

They sign in with `buddies login --server https://buddies.acme.dev`, and the rest is
as in [Getting started](getting-started.md#install-the-client). To let them sign in
with their work account instead of a token, add the
[sign-in settings](sign-in.md) to the same `.env` and run `docker compose up -d`
again.

Only Caddy, which holds the certificate, listens to the outside. The server itself
is at `127.0.0.1:8090` and the database has no port at all. Everything starts again
with the machine.

## Which repos it is for

Agents are connected on a developer's machine, not in one repo, so they would also
tell the server about the projects somebody works on at home. `BUDDIES_REPOS` keeps
those out. It names what the server is for, separated by commas:

```sh
BUDDIES_REPOS=github.com/acme,github.com/ada/shop,git.acme.dev
```

An owner stands for every repo below it, and a host for every repo on it. A repo goes
by its `origin`, so a fork under somebody's own account is not covered by its
company's name.

- The hook asks the server what it is for and checks each repo on the developer's
  machine. About any other repo it sends nothing, not even its name.
- Agents are told not to use the tools in other repos. If one does anyway, the server
  turns the call down and keeps nothing of it.
- `buddies login` and `buddies status` tell each developer what the server is for.

Left out, the server is for every repo its members work in, which is fine for trying
it and not for a company. A change reaches everybody's machine within ten minutes. It
deletes nothing: what the server had about other repos stays in the database and is no
longer given out, apart from
[lessons wider than a repo](teams.md#lessons-wider-than-a-repo).

Clients up to 0.1.3 do not check for themselves: they still send the repo's name and
file paths, and the server turns them down.

## Behind a proxy you already have

Leave the first two lines out of `.env` and point the proxy, or a tunnel such as
Tailscale's, at `http://127.0.0.1:8090`.

## On a platform that runs containers

The image is `ghcr.io/y11t0/buddies-server`, for Intel and ARM. It needs:

- `BUDDIES_DATABASE_URL`, the address of a Postgres 15 or newer:
  `postgresql://user:password@host:5432/buddies`. Search by meaning also needs the
  pgvector extension there.
- `BUDDIES_REPOS`, [the repos it is for](#which-repos-it-is-for).
- Port 8090 published over HTTPS. `BUDDIES_PORT` changes the port.
- `/health` as the path to check. It answers 200 only when the database does too.

The container keeps nothing on disk and creates its tables when it starts. With
[sign-in](sign-in.md) set up, run a single instance: a sign-in has to end at the one
where it began.

Run the server's own commands, such as `buddies-server member add ada`, in the
container, or anywhere else with the image and the same `BUDDIES_DATABASE_URL`.

## Updating

```sh
curl -fsSLO https://raw.githubusercontent.com/y11t0/buddies/main/compose.yaml
docker compose pull
docker compose up -d
```

The first line matters for new settings: `BUDDIES_REPOS`, which came with 0.1.4, does
not reach the server through an older `compose.yaml`. Your own settings are in `.env`
and stay.

The new server brings the tables up to date when it starts. There is no way back to
an older version from there except a backup, so make one first.

Update the server first, then the client on each developer's machine, with the same
command that installed it:

```sh
curl -fsSL https://buddies.y11t0.me/install.sh | sh
```

The clients do not have to follow at once: one from the same 0.1 goes on working with
a newer server, and `buddies status` says when it is older. A release that older
clients do not work with raises the second number, to 0.2.0. Do update the clients
along with a server that goes to 0.1.5, though: older ones show a teammate's decision
as your own.

## Backing up

The database is all there is to keep:

```sh
docker compose exec -T db pg_dump -U buddies -Fc buddies > buddies.dump
```

To put it back, on this machine or a new one, start the database alone, load the
backup, then start the rest:

```sh
docker compose down
docker compose up -d --wait db
docker compose exec -T db pg_restore -U buddies -d buddies --clean --if-exists < buddies.dump
docker compose up -d
```

The tokens members have go on working. The backup holds every lesson, so keep it
where you would keep the code.
