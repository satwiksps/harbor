# Roadmap

Reeve lets AI agents work in an online store while the people running it keep the final say. It currently runs as a gateway for one WooCommerce store. This page describes the path to 1.0. Order can change, and items are only done when they are in the [changelog](CHANGELOG.md).

## Before 1.0

**Install anywhere**

- Start with Docker Compose and finish setup in the browser, without Kubernetes
- Store connection credentials encrypted in PostgreSQL
- Wait for the database instead of exiting at startup ([#23](https://github.com/satwiksps/harbor/issues/23))
- Published images for x86-64 and ARM

**Your own stores**

- WooCommerce: products, stock, orders, refunds, coupons and customers, for more than one store
- Shopify with the same tools and rules
- Any other MCP server, as today

**Rules and approvals**

- Allow, block or ask for approval by tool, person, amount, percentage change and daily total
- Try a rule against past activity before turning it on
- An approval queue that works for every connected AI client, showing values before and after
- Alerts by webhook, Slack and email

**Access**

- OAuth sign-in for MCP clients, so each person connects as themselves ([#21](https://github.com/satwiksps/harbor/issues/21))
- Key expiry ([#22](https://github.com/satwiksps/harbor/issues/22))

**Assistant**

- A choice of model provider, including local models
- Repeatable evaluations of tool choice, rule following and resistance to instructions hidden in store data

**Running it for real**

- More than one copy behind a load balancer ([#19](https://github.com/satwiksps/harbor/issues/19))
- Data retention settings ([#20](https://github.com/satwiksps/harbor/issues/20))
- Metrics and traces
- A redesigned console and a public demo that needs no account

## Not planned

- Hosting other people's stores as a service
- Letting a model approve its own actions
- Replacing a store's own admin

Want something moved up, or want to build part of it? Open an issue. See [Contributing](CONTRIBUTING.md).
