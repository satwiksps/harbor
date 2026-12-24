<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/reeve-banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/reeve-banner.svg">
    <img src=".github/assets/reeve-banner.svg" alt="Reeve" width="666">
  </picture>
</p>

<p align="center">
  <strong>A self-hosted gateway between AI clients and your WooCommerce stores.</strong>
</p>

<p align="center">
  <a href="https://github.com/satwiksps/reeve/actions/workflows/ci.yaml"><img src="https://github.com/satwiksps/reeve/actions/workflows/ci.yaml/badge.svg?branch=main" alt="Checks"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue" alt="License: Apache 2.0"></a>
  <a href="https://docs.harbor.satwiksps.site/"><img src="https://img.shields.io/badge/docs-read-136b69" alt="Documentation"></a>
</p>

Your team wants Claude, Cursor or ChatGPT to look up orders and update products. Handing everyone the store's API keys is not a good answer. Reeve gives your team one address instead, where each person signs in as themselves:

- **Works with the store you have.** Enter its address and an API key. Products, stock, orders, refunds, coupons, customers and sales, for as many stores as you run. No plugin.
- **Credentials stay on your server.** AI clients and teammates never see them. They are encrypted in your database.
- **You decide what each person may do**, one tool at a time. Customers' names and addresses have tools of their own, so order lookups don't reveal them.
- **You keep the final say.** Changes wait for a person to approve them, with the values before and after. [Rules](https://docs.harbor.satwiksps.site/approvals/) let small ones through and block others, by amount, percentage, person or daily total. This works in every AI client, and an AI can never approve its own request.
- **Careful with money.** An approved refund runs once. If the answer gets lost, trying again does not pay it twice.
- **You can see what happened.** Every call has a name, a tool, a duration and an outcome.
- **Works with the clients people already use**, through the [Model Context Protocol](https://modelcontextprotocol.io/).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/console-dark.png">
  <img src=".github/assets/console.png" alt="The Overview of the Reeve console: changes waiting for approval with their values before and after, a week of activity, the latest changes and the state of each store" width="1000">
</picture>

<p align="center"><sub>The console with a made-up shop.</sub></p>

## Try it

With [Docker](https://docs.docker.com/get-started/get-docker/) and Git installed:

```sh
git clone https://github.com/satwiksps/reeve.git
cd reeve
docker compose -f compose.yaml -f compose.sample-store.yaml up -d
docker compose logs reeve
```

The log prints a link. Open it to create your account. Reeve is at [localhost:8080](http://localhost:8080), already connected to a sample WooCommerce shop at [localhost:8081](http://localhost:8081). The first start builds the images, which takes a few minutes.

To start with your own store instead, run `docker compose up -d` on its own and choose **Connect a store**. The [WooCommerce guide](https://docs.harbor.satwiksps.site/woocommerce/) shows where to create the key.

## Connect an AI client

For Claude Code:

```sh
claude mcp add --transport http reeve http://localhost:8080/mcp
```

Then run `/mcp` in it and choose `reeve`. Your browser opens Reeve, where you sign in and agree. Clients that cannot do this, and scripts, use a personal key.

Ask it, "What orders came in today?" Then ask for a change, and decide about it under **Approvals**. See the guide for [Claude, ChatGPT, Cursor, VS Code and others](https://docs.harbor.satwiksps.site/external-clients/).

## Run it for a team

Point a domain at a server and let Reeve get its own certificate:

```sh
REEVE_DOMAIN=reeve.example.com docker compose -f compose.yaml -f compose.https.yaml up -d
```

[Configuration](https://docs.harbor.satwiksps.site/configuration/) covers other proxies and hosting platforms. [Running Reeve](https://docs.harbor.satwiksps.site/operations/) covers backups, upgrades and recovery.

## How it works

```mermaid
flowchart LR
    C[Claude, Cursor,<br>your own agent] -->|Sign-in or<br>personal key| R
    W[Console and<br>built-in chat] -->|Session| R
    subgraph S[Your server]
        R[Reeve<br>permissions, rules,<br>approvals, activity] --> P[(PostgreSQL)]
    end
    R -->|Store key| T[WooCommerce<br>stores]
    R -->|Connection credential| M[Any other<br>MCP server]
```

For every call, Reeve checks the person, their permissions and your rules, validates the arguments, adds the connection's credential, and records the outcome. It blocks connections to private networks, limits how long and how much a tool can return, and never repeats a change by itself. The [architecture](https://docs.harbor.satwiksps.site/system-design/) page explains the design and the alternatives considered, and the [security model](https://docs.harbor.satwiksps.site/threat-model/) says what it does and does not protect against.

## Status

Reeve has not reached 1.0, and settings may still change between versions. Next is a built-in Shopify connection. Follow the [roadmap](ROADMAP.md) and the [changelog](CHANGELOG.md).

It was developed as Harbor, and some addresses still use that name.

## Contributing

Bug reports and pull requests are welcome. Start with the [contributing guide](CONTRIBUTING.md), and report security problems [privately](SECURITY.md).

Reeve is released under the [Apache License 2.0](LICENSE).
