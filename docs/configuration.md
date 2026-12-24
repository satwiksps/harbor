# Configuration

Reeve reads its settings from environment variables. With Compose, put them in a file named `.env` next to `compose.yaml` and run `docker compose up -d` to apply them.

## Share Reeve with a team

Reeve needs a domain name and HTTPS before other people use it, because sign-in cookies and keys travel with every request.

On a server with a public address, point a domain at it and allow inbound ports 80 and 443. Then:

```sh
echo 'REEVE_DOMAIN=reeve.example.com' >> .env
docker compose -f compose.yaml -f compose.https.yaml up -d
```

[Caddy](https://caddyserver.com/) gets a certificate, renews it and passes requests to Reeve. Port 8080 is no longer published.

### Use your own reverse proxy

Point the proxy at port 8080 and set two variables:

```text
REEVE_PUBLIC_URL=https://reeve.example.com
REEVE_TRUSTED_PROXIES=10.0.0.5
```

`REEVE_TRUSTED_PROXIES` takes addresses or ranges, separated by commas. Reeve believes `X-Forwarded-For` only from these, and uses it to limit sign-in attempts per visitor. If you leave it out, every visitor shares the proxy's limit. If it covers too much, visitors can choose their own address.

Chat answers can take up to two minutes, so allow at least 130 seconds before the proxy gives up on a response.

### Use a hosting platform

Any platform that runs a container and offers PostgreSQL 15 or newer works. Build the included `Dockerfile` and set:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | The platform usually sets this. `postgres://` addresses work as they are |
| `REEVE_PUBLIC_URL` | The address the platform gives you |
| `REEVE_SECRET_KEY` | At least 32 random characters, for example from `openssl rand -base64 48` |
| `REEVE_TRUSTED_PROXIES` | The platform's proxy range |

Reeve listens on `PORT` when it is set, and on 8080 otherwise. Use `/health/ready` as the health check. Always set `REEVE_SECRET_KEY` on platforms without a persistent disk: a generated key would be lost on the next deployment, together with every saved credential.

### Run several copies

Several copies keep Reeve available while one restarts or fails, and share the load. They need the same database and the same secret key.

With the HTTPS setup, set the number in `.env` and apply it:

```sh
echo 'REEVE_COPIES=2' >> .env
docker compose -f compose.yaml -f compose.https.yaml up -d
```

Caddy sends each request to the copy with the least to do, and tries another when one does not answer. All copies on one server share the generated secret key. On separate servers, set `REEVE_SECRET_KEY` yourself.

One copy at a time checks connections and deletes old records. If it stops, another takes over within a minute. Limits on sign-in and requests are counted across all copies. These still count per copy, so allow for them when you add more:

| Per copy | Limit |
| --- | --- |
| Calls at the same time to one connection | 4 |
| Chat answers at the same time | 3 |
| Password checks at the same time | 2 |
| Database connections | Up to 15 |

PostgreSQL remains a single point of failure. Use a managed database with failover if that matters to you.

## Settings

### Main settings

| Variable | Default | Purpose |
| --- | --- | --- |
| `REEVE_PUBLIC_URL` | `http://localhost:8080` | The exact address people and AI clients use, without a path. Invitation links, cookies and accepted browser requests follow it |
| `DATABASE_URL` | Set by Compose | PostgreSQL connection address |
| `REEVE_SECRET_KEY` | Created on first start | Signs sessions and encrypts saved credentials. At least 32 characters |
| `REEVE_PREVIOUS_SECRET_KEYS` | Empty | Earlier keys, separated by commas, while you [change the key](operations.md#change-the-secret-key) |
| `REEVE_DATA_DIR` | `/data` in the image | Where the generated key is kept |
| `REEVE_TRUSTED_PROXIES` | `127.0.0.1` | Proxies allowed to report a visitor's address |
| `REEVE_ALLOWED_INTERNAL_HOSTS` | Empty | Exact names of stores and MCP servers on your private network, separated by commas. Without this, Reeve only connects to public HTTPS addresses |
| `REEVE_STORE_URL` | Empty | Adds an **Open store** link to the console |
| `REEVE_APP_SIGN_IN` | `true` | Lets AI clients connect by [signing in](external-clients.md#connect-by-signing-in). Needs HTTPS or a `localhost` address. With `false`, only personal keys work |

### Assistant

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Empty | Turns on chat in the console |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | Model used for chat |
| `REEVE_GEMINI_REQUEST_TIMEOUT_SECONDS` | `45` | Longest wait for one model response, 5 to 90 |
| `REEVE_CHAT_TIMEOUT_SECONDS` | `120` | Longest time for a whole answer, 30 to 180 |

### Alerts by email

Needed only to send [approval alerts](approvals.md#get-alerts) by email.

| Variable | Purpose |
| --- | --- |
| `REEVE_SMTP_URL` | Your mail server, such as `smtp://user:password@mail.example.com:587`. Use `smtps://` for servers that expect encryption from the start, usually on port 465. Write special characters in the password as `%40` and so on |
| `REEVE_EMAIL_FROM` | The sender, such as `reeve@example.com` |

Reeve encrypts the connection whenever the server offers it, and refuses to send a password without encryption.

### Limits

| Variable | Default | Purpose |
| --- | --- | --- |
| `REEVE_TOOL_TIMEOUT_SECONDS` | `30` | Longest time for one tool call, 1 to 120 |
| `REEVE_DISCOVERY_TIMEOUT_SECONDS` | `8` | Longest time to read a server's tool list |
| `REEVE_HEALTH_INTERVAL_SECONDS` | `15` | Time between checks of MCP servers. Stores are checked every five minutes |
| `REEVE_SESSION_HOURS` | `12` | How long a browser stays signed in |
| `REEVE_APPROVAL_HOURS` | `24` | How long a request waits for [approval](approvals.md), 1 to 720 |
| `REEVE_ACTIVITY_RETENTION_DAYS` | `90` | How long Activity goes back. `0` keeps everything |

Reeve deletes older activity once an hour. Expired sign-ins and invitations go after a week, whatever this is set to, and so do the details of [decided approvals](approvals.md#what-is-kept). Deleted records stay in the backups you made before.

### Unattended setup

These are read once, on an installation with no accounts. Remove the password from the environment afterwards.

| Variable | Purpose |
| --- | --- |
| `REEVE_ADMIN_EMAIL`, `REEVE_ADMIN_PASSWORD` | Create the administrator without the browser. The password needs at least 12 characters |
| `REEVE_ADMIN_NAME` | Defaults to `Administrator` |
| `REEVE_INITIAL_CONNECTIONS` | A JSON list of connections. Each has `name`, `slug` and `url`. An MCP server can add `credential` (a bearer token) and `read_tools` (tools members may use). A store adds `"kind": "woocommerce"`, `consumer_key` and `consumer_secret`, and members can look things up in it |

The Compose files pass on the settings most installations need. To use another one, add it under `environment` in a `compose.override.yaml` file.

### Compose only

| Variable | Default | Purpose |
| --- | --- | --- |
| `REEVE_HOST_PORT` | `8080` | Port on your computer |
| `REEVE_BIND` | `127.0.0.1` | Address to listen on. Leave it unless a proxy on another machine connects |
| `REEVE_DOMAIN` | None | Domain for `compose.https.yaml` |
| `REEVE_COPIES` | `1` | Number of copies behind `compose.https.yaml` |
| `POSTGRES_PASSWORD` | `reeve` | Applies when the database is first created. The database is not reachable from outside Compose |
