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

## Behind a proxy you already have

Leave the two lines out of `.env` and point the proxy, or a tunnel such as
Tailscale's, at `http://127.0.0.1:8090`.

## On a platform that runs containers

The image is `ghcr.io/y11t0/buddies-server`, for Intel and ARM. It needs:

- `BUDDIES_DATABASE_URL`, the address of a Postgres 15 or newer:
  `postgresql://user:password@host:5432/buddies`. Search by meaning also needs the
  pgvector extension there.
- Port 8090 published over HTTPS. `BUDDIES_PORT` changes the port.
- `/health` as the path to check. It answers 200 only when the database does too.

The container keeps nothing on disk and creates its tables when it starts. With
[sign-in](sign-in.md) set up, run a single instance: a sign-in has to end at the one
where it began.

Run the server's own commands, such as `buddies-server member add ada`, in the
container, or anywhere else with the image and the same `BUDDIES_DATABASE_URL`.

## Updating

```sh
docker compose pull
docker compose up -d
```

The new server brings the tables up to date when it starts. There is no way back to
an older version from there except a backup, so make one first.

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
