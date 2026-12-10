# Running Reeve

How to keep an installation healthy: backups, upgrades, recovery and diagnosis. For settings, see [Configuration](configuration.md).

## Back up

Two things matter, and each is useless without the other:

- **The database** holds accounts, connections, permissions and activity.
- **The secret key** decrypts the credentials saved in it.

```sh
docker compose exec postgres pg_dump -U reeve -Fc -f tmp/reeve.dump reeve
docker compose cp postgres:tmp/reeve.dump reeve.dump
docker compose cp reeve:data/secret-key reeve-secret-key
```

Skip the last line if you set `REEVE_SECRET_KEY` yourself, and keep that value instead. Store the key and the database copy in different places, so one leak does not expose your store credentials. Reeve keeps running during a backup.

Your store is not part of this. Back it up with its own tools.

## Restore

On a new server, get the same version of Reeve and put the saved key in `.env`:

```text
REEVE_SECRET_KEY=the contents of reeve-secret-key
```

Then load the database before starting Reeve:

```sh
docker compose up -d --wait postgres
docker compose cp reeve.dump postgres:tmp/reeve.dump
docker compose exec postgres pg_restore -U reeve -d reeve --clean --if-exists tmp/reeve.dump
docker compose up -d
```

Sign in, open **Connections** and check that each one says Connected. Practise this once before you need it.

## Upgrade

Read the [changelog](https://github.com/satwiksps/reeve/blob/main/CHANGELOG.md), [back up](#back-up), then:

```sh
git pull
docker compose up -d --build
```

Reeve updates its database by itself when it starts. It does not undo those changes, so going back to an older version means restoring the backup you made before upgrading.

PostgreSQL stays on major version 17. Do not change that number in `compose.yaml` on an existing installation: moving to a new major version needs a dump and restore.

## Reset a password

Whoever can run commands on the server can reset any account:

```sh
docker compose exec reeve python -m reeve.admin reset-password you@example.com
```

It asks for the new password twice and signs the account out of every browser. Personal keys and connected apps keep working, so end them in the console if the account may have been misused.

## Change the secret key

Do this if the key may have leaked. Put the new key first and keep the old one until Reeve has restarted:

```text
REEVE_SECRET_KEY=the new key
REEVE_PREVIOUS_SECRET_KEYS=the old key
```

If Reeve created the old key, it is in the `reeve-secret-key` file from your [backup](#back-up).

Run `docker compose up -d`. Reeve encrypts every saved credential again with the new key during startup. When the connections work, remove `REEVE_PREVIOUS_SECRET_KEYS` and apply that change too. If the old key leaked together with a copy of the database, also replace the credentials in your store and other services.

## Check health

| Address | Meaning |
| --- | --- |
| `/health/live` | The process is running |
| `/health/ready` | The process can use its database. Point monitoring here |

```sh
docker compose ps
docker compose logs --tail 100 reeve
```

Reeve does not log requests, tool arguments or credentials. Look in **Activity** for who called which tool, how long it took and how it ended.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| Reeve restarts over and over | `docker compose logs reeve` names the setting that is missing or wrong |
| `Set REEVE_SECRET_KEY to at least 32 random characters` | The key is too short, or the data directory is missing and no key is set |
| `Reeve cannot write to its data directory` | A folder mounted at `/data` must be writable by user 10001 |
| `password authentication failed` | `POSTGRES_PASSWORD` changed after the database was created. Put the old value back |
| "The saved credential cannot be read with the current secret key" | The secret key changed. Restore the old one as shown above, or enter the credential again |
| A connection says Unreachable | Open it to read the last error. For a server on your own network, its exact name must be in `REEVE_ALLOWED_INTERNAL_HOSTS` |
| A connection works but its calls fail | The MCP server answers while the store behind it does not. The error in **Activity** shows which |
| Everyone gets "Too many requests" at sign-in | Reeve sees one address for all visitors. Set `REEVE_TRUSTED_PROXIES` |
| Chat says it is rate limited | The model provider's quota ran out. Other tools and AI clients are not affected |
