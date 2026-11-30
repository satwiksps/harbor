# Roadmap

Reeve lets AI agents work in an online store while the people running it keep the final say. Today it connects WooCommerce stores and any MCP server, and asks a person before changes that your rules do not allow. This page describes the path to 1.0. Order can change, and items are only done when they are in the [changelog](CHANGELOG.md).

## Before 1.0

**Install anywhere**

- Published images for x86-64 and ARM
- A Helm chart for any Kubernetes cluster

**Your own stores**

- Shopify with the same tools and rules as WooCommerce

**Access**

- OAuth sign-in for MCP clients, so each person connects as themselves ([#21](https://github.com/satwiksps/reeve/issues/21))

**Assistant**

- A choice of model provider, including local models
- Repeatable evaluations of tool choice, rule following and resistance to instructions hidden in store data

**Running it for real**

- Metrics and traces
- A redesigned console and a public demo that needs no account

## Not planned

- Hosting other people's stores as a service
- Letting a model approve its own actions
- Replacing a store's own admin

Want something moved up, or want to build part of it? Open an issue. See [Contributing](CONTRIBUTING.md).
