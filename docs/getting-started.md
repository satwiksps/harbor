# Installation

Reeve runs as one container next to a PostgreSQL database. Docker Compose starts both.

## Before you start

You need [Docker](https://docs.docker.com/get-started/get-docker/) with Compose 2.24 or newer, Git, and about 1 GB of free memory. The optional sample store needs another 1 GB. Linux, macOS and Windows all work.

## Start Reeve

```sh
git clone https://github.com/satwiksps/harbor.git reeve
cd reeve
docker compose up -d --wait
```

The first start builds the image, which takes a few minutes. When it finishes, ask Reeve for the setup link:

```sh
docker compose logs reeve
```

```text
Reeve has no administrator yet. Finish setup at http://localhost:8080/setup#k3v9q-...
```

Open that link and create the administrator account. The code in the link stops anyone else from claiming a new installation, and it stops working once the account exists.

Reeve only accepts connections from your own computer at this point. To share it with a team, [put it behind HTTPS](configuration.md#share-reeve-with-a-team) first.

## Try the sample store

The sample store is a WooCommerce shop with made-up products, already connected to Reeve. Use it to try things without touching a real store:

```sh
docker compose -f compose.yaml -f compose.sample-store.yaml up -d
```

| Address | What it is |
| --- | --- |
| [localhost:8080](http://localhost:8080) | Reeve |
| [localhost:8081](http://localhost:8081) | The shop, where you can place cash-on-delivery test orders |
| [localhost:8081/wp-admin](http://localhost:8081/wp-admin) | Store admin; sign in as `storekeeper` with password `sample-store-only` |

Connections are added when Reeve starts for the first time. If you already set Reeve up without the sample store, add them yourself in **Connections**, or [start over](#start-over).

The sample passwords and keys are public. Never expose this setup to the internet.

## Connect your own tools

Open **Connections** and choose **Add connection**. Enter the address of any MCP server that uses Streamable HTTP, and its token if it needs one. New tools start as administrator-only. Review each tool, then allow members to use the ones that only read data.

For a WooCommerce store, install the [WordPress MCP Adapter](https://developer.woocommerce.com/docs/features/mcp/) and add its address. A built-in WooCommerce connection that needs no plugin is on the [roadmap](https://github.com/satwiksps/harbor/blob/main/ROADMAP.md).

Then create a personal key under **Team & keys** and [connect an AI client](external-clients.md).

## Turn on the built-in assistant

The console's chat uses Google Gemini and is optional. Create a key in [Google AI Studio](https://aistudio.google.com/apikey), then put it in a file named `.env` next to `compose.yaml`:

```text
GEMINI_API_KEY=your-key
```

Run `docker compose up -d` again to apply it.

## Stop, start and remove

```sh
docker compose stop     # stop, keep everything
docker compose up -d    # start again
```

### Start over

This deletes every account, connection and activity record, and the sample store if you used it:

```sh
docker compose -f compose.yaml -f compose.sample-store.yaml down --volumes
```

## If something goes wrong

| What you see | What to do |
| --- | --- |
| `port is already allocated` | Another program uses port 8080. Set `REEVE_HOST_PORT=8090` in `.env` and start again |
| "Open Reeve at ..." when signing in | You opened a different address, such as `127.0.0.1` instead of `localhost`. Use the one shown, or set `REEVE_PUBLIC_URL` |
| No setup link in the log | An administrator already exists. If you lost the password, [reset it](operations.md#reset-a-password) |
| `Waiting for the database` for more than a minute | Run `docker compose logs postgres` and look for the reason |
| A sample connection is Unreachable | The store takes a minute or two on first start. Reeve checks again every 15 seconds |
