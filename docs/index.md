# Reeve

Reeve sits between AI clients and the tools that run your store. Connect your services once, decide what each person may do, and let your team work from the AI client they already use. Every call runs under a person's own identity and appears in Activity.

[Install Reeve](getting-started.md) with one command, or read [how it works](system-design.md). The source is on [GitHub](https://github.com/satwiksps/reeve) under the Apache License 2.0.

## How it works

The **Model Context Protocol (MCP)** lets an AI client discover tools and call them. Without something in between, every person needs every service's credentials, and nobody can see what an assistant did.

Reeve is an MCP **gateway**. AI clients connect to one address, where each person signs in. Reeve checks what that person may do, adds the right credential, passes the call to your store or another service and records the result. The person and the AI client never see the credential.

| Part | What it does |
| --- | --- |
| **Connections** | Your [WooCommerce stores](woocommerce.md) and any MCP servers, each with its own encrypted credential |
| **Permissions** | Every new tool is administrator-only until you allow members to use it |
| **Rules** | What may happen by itself, what [a person approves first](approvals.md), and what is blocked |
| **Connected apps and keys** | People sign in from [their AI client](external-clients.md), or use a personal key. Ending one takes effect on the next call |
| **Activity** | Who called which tool, how long it took and how it ended |
| **Chat** | An optional assistant in the console, under the same rules |

## Choose a guide

| Your task | Guide |
| --- | --- |
| Run Reeve | [Installation](getting-started.md) |
| Connect your store | [WooCommerce stores](woocommerce.md) |
| Decide what needs approval | [Rules and approvals](approvals.md) |
| Connect Claude, Cursor or another AI client | [AI clients](external-clients.md) |
| Invite people and manage access | [Using the console](user-guide.md) |
| Put it on a domain and change settings | [Configuration](configuration.md) |
| Back up, upgrade and recover | [Running Reeve](operations.md) |
| Understand permissions and limits | [Security](threat-model.md) |
| Understand the design | [Architecture](system-design.md) |
| Change the code | [Development](development.md) |

## Current limits

Reeve has not reached 1.0. Today it serves one team per installation. A built-in Shopify connection is on the [roadmap](https://github.com/satwiksps/reeve/blob/main/ROADMAP.md).
