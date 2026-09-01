<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/reeve-banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/reeve-banner.svg">
    <img src=".github/assets/reeve-banner.svg" alt="REEVE: a team MCP gateway" width="666">
  </picture>
</p>

<p align="center">
  <strong>One gateway for your team's commerce tools.</strong>
</p>

<p align="center">
  A <a href="https://docs.harbor.satwiksps.site/#how-it-works">Model Context Protocol gateway</a> for WooCommerce with <a href="https://docs.harbor.satwiksps.site/user-guide/#roles-and-permissions">personal keys and role-based access</a>.
</p>

<p align="center">
  <a href="https://github.com/satwiksps/harbor/actions/workflows/ci.yaml"><img src="https://github.com/satwiksps/harbor/actions/workflows/ci.yaml/badge.svg?branch=main" alt="Checks"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue" alt="License: Apache 2.0"></a>
</p>

<table align="center" width="100%">
  <tr>
    <td align="center" valign="top" width="33%">
      <picture><source media="(prefers-reduced-motion: reduce)" srcset=".github/assets/live-dot-static.svg"><img src=".github/assets/live-dot.svg" alt="Live" width="12" height="12"></picture><br>
      <strong>Store</strong><br>
      <a href="https://store.harbor.satwiksps.site/">https://<wbr>store.<wbr>harbor.<wbr>satwiksps.<wbr>site/</a>
    </td>
    <td align="center" valign="top" width="33%">
      <picture><source media="(prefers-reduced-motion: reduce)" srcset=".github/assets/live-dot-static.svg"><img src=".github/assets/live-dot.svg" alt="Live" width="12" height="12"></picture><br>
      <strong>Console</strong><br>
      <a href="https://harbor.satwiksps.site/">https://<wbr>harbor.<wbr>satwiksps.<wbr>site/</a>
    </td>
    <td align="center" valign="top" width="33%">
      <picture><source media="(prefers-reduced-motion: reduce)" srcset=".github/assets/live-dot-static.svg"><img src=".github/assets/live-dot.svg" alt="Live" width="12" height="12"></picture><br>
      <strong>Docs</strong><br>
      <a href="https://docs.harbor.satwiksps.site/">https://<wbr>docs.<wbr>harbor.<wbr>satwiksps.<wbr>site/</a>
    </td>
  </tr>
</table>

<p align="center"><sub>Login details for the hosted console are available on request.</sub></p>

> [!NOTE]
> Reeve was developed as Harbor and is being rebuilt into something any store team can install. The hosted console and store still run the last Harbor release. See the [roadmap](ROADMAP.md) for what is coming before 1.0 and the [changelog](CHANGELOG.md) for what has landed.

## Run locally

Clone this repository, then open PowerShell at its root. [Prerequisites](https://docs.harbor.satwiksps.site/getting-started/#prerequisites): PowerShell 7, Docker Desktop with Linux containers and 8 GB allocated, Git, kubectl, Python 3.12 and uv.

```powershell
uv sync --frozen
pwsh -File scripts/bootstrap.ps1
```

[Bootstrap](https://docs.harbor.satwiksps.site/getting-started/#start-the-system) installs pinned Helm/k3d and builds the system. Open [the local console](http://reeve.localhost:8080) or [store](http://store.localhost:8080); find separate Reeve and WordPress [credentials](https://docs.harbor.satwiksps.site/getting-started/#sign-in) in `.secrets/development.json`. [Optional Gemini setup](https://docs.harbor.satwiksps.site/getting-started/#configure-optional-chat) enables chat and requires available provider quota.

## Deploy on a VPS

1. [Prepare a dedicated Linux host](https://docs.harbor.satwiksps.site/operations/#prepare-the-public-host): install k3s with Secret encryption, Helm and cert-manager; configure console/store DNS and firewall rules.
2. [Build and import a release](https://docs.harbor.satwiksps.site/operations/#deploy-a-reviewed-release), then run `sudo bash scripts/deploy-vps.sh CONSOLE_HOST STORE_HOST ADMIN_EMAIL TAG`. The helper generates fresh production credentials on first installation.
3. Review [production values](https://docs.harbor.satwiksps.site/operations/#manual-deployment-configuration): DNS, TLS ingress, storage class/sizes and existing Secrets. [Verify the deployment](https://docs.harbor.satwiksps.site/development/#testing-a-public-deployment) and schedule [off-node backups](https://docs.harbor.satwiksps.site/operations/#schedule-off-node-backups).

To replace the VM without downtime, deploy and test the new host before changing DNS; see [Move to a new host](https://docs.harbor.satwiksps.site/operations/#move-to-a-new-host).

## Use Reeve

- **[Place an order](https://docs.harbor.satwiksps.site/user-guide/#use-the-sample-store):** add a product to the cart, review quantities and checkout with fictional details and an Indian address. Choose Cash on delivery. No payment or shipment occurs.
- **[Use chat](https://docs.harbor.satwiksps.site/user-guide/#use-chat-and-review-writes):** sign in and ask `What orders came in today?`. Administrators review and approve proposed writes; members use permitted read tools.
- **[Connect an external client](https://docs.harbor.satwiksps.site/external-clients/#connect-a-client):** create a [personal key](https://docs.harbor.satwiksps.site/user-guide/#create-an-api-key), select Streamable HTTP, and set `http://reeve.localhost:8080/mcp` with `Authorization: Bearer <KEY>`. Hosted endpoint: `https://harbor.satwiksps.site/mcp`. [MCP Inspector](https://docs.harbor.satwiksps.site/external-clients/#mcp-inspector) can list and call tools without Gemini.

## Verify the main flows

Use one administrator and one member account. The automated checks run against a deployed instance; see [checks against a running application](https://docs.harbor.satwiksps.site/development/#checks-against-a-running-application).

| Flow | Check by hand | Automated check |
| --- | --- | --- |
| Storefront checkout | Add a product to the cart, check out with Cash on delivery, then find the order in WooCommerce admin | [`tests.browser_acceptance`](tests/browser_acceptance.py), [`tests.live_order_journey`](tests/live_order_journey.py) |
| Chat creates a product | As an administrator, ask chat to create a product with a name and price, approve the card, then open the store | [`tests.browser_acceptance`](tests/browser_acceptance.py) |
| Today's orders through chat | Place an order, then ask chat `What orders came in today?` | [`tests.browser_acceptance`](tests/browser_acceptance.py) |
| External client discovery | Connect MCP Inspector to `/mcp` with the member's key and list tools from all enabled servers | [`tests.acceptance`](tests/acceptance.py), [`tests.external_agent`](tests/external_agent.py) |
| One prompt, two upstreams | Ask for today's orders and the shipping policy in one prompt | [`tests.acceptance --chat`](tests/acceptance.py), [`tests.external_agent`](tests/external_agent.py) |
| Key revocation | Revoke the member's key; their next call is rejected, even on an open connection | [`tests.acceptance`](tests/acceptance.py) |
| Disabled upstream | Disable a connection; its tools disappear from chat and the external client, and stale calls fail | [`tests.acceptance`](tests/acceptance.py) |
| Upstream failure | Run `kubectl -n reeve scale deployment/shipping-mcp --replicas=0`; the other servers keep working and Connections shows shipping as Unreachable. Scale it back to `1` afterwards | [`scripts/verify_failure.py`](scripts/verify_failure.py) |
| Activity attribution | Open Activity; each call shows the user, server, tool, time, duration and outcome | [`tests.acceptance`](tests/acceptance.py) |

## Source and design

```mermaid
flowchart TB
    UI[React console] -->|Session cookie| API[FastAPI and MCP gateway]
    CLI[External MCP client] -->|Bearer key| API
    API --> PG[(PostgreSQL)]
    API -->|Service credentials| MCP[Commerce, policies and shipping MCP]
    MCP -->|Commerce REST calls| WP[WordPress + WooCommerce]
    WP --> DATA[(MariaDB and WordPress files)]
```

| Component | Source |
| --- | --- |
| React/TypeScript dashboard | [dashboard/](dashboard/) |
| Python/FastAPI backend and MCP gateway | [reeve/](reeve/), [gateway.py](reeve/gateway.py) |
| Custom WooCommerce MCP server | [commerce.py](upstreams/commerce.py), [server.py](upstreams/server.py) |
| Chat agent and independent MCP client | [chat.py](reeve/chat.py), [ask_gateway.py](examples/ask_gateway.py) |
| Helm chart and environment values | [chart/](deploy/chart/), [local](deploy/values-local.yaml), [production](deploy/values-prod.yaml) |

[Architecture](https://docs.harbor.satwiksps.site/system-design/#components) keeps identity, registry and chat together to simplify a single-team deployment. [PostgreSQL](https://docs.harbor.satwiksps.site/system-design/#technology-stack) stores application state; WooCommerce owns commerce data and exposes it through its [REST API](https://docs.harbor.satwiksps.site/system-design/#store-correctness). [Aggregation and routing](https://docs.harbor.satwiksps.site/system-design/#discovery-routing-and-failures) use collision-safe aliases, independent catalogs, deadlines and permission checks. Failed upstreams do not block others; uncertain writes are not retried automatically.

The [deployment tradeoff](https://docs.harbor.satwiksps.site/system-design/#local-and-production) is one replica per component, node-local storage and process-local rate limits. OAuth, image-based server provisioning, multi-store tenancy and horizontal scaling are outside the implemented scope.

## Security boundaries

[Members](https://docs.harbor.satwiksps.site/threat-model/#identity-and-permissions) can read records exposed by allowed tools without seeing shared credentials; they cannot manage teammates or inspect another user's keys or Activity. Administrators control team access. [Client tokens stay at the gateway](https://docs.harbor.satwiksps.site/threat-model/#registered-servers-and-network-access); upstreams receive only their configured credential, preventing them from reusing a member's gateway token. [Untrusted tool descriptions](https://docs.harbor.satwiksps.site/threat-model/#chat-and-write-approval) can manipulate model choices, so authorization remains server-side and dashboard writes require approval. External administrator clients can write directly.

## Implemented stand-out features

| Feature | Implementation and limits |
| --- | --- |
| VPS deployment | [Same Helm chart on k3s, DNS and HTTPS](https://docs.harbor.satwiksps.site/operations/#vps-configuration) |
| Tool permissions | [Role-based discovery filtering and direct-call rejection](https://docs.harbor.satwiksps.site/threat-model/#identity-and-permissions) |
| Large catalogs | [Search before schema selection](https://docs.harbor.satwiksps.site/system-design/#large-tool-catalogs-in-chat); [500 synthetic tools tested](tests/backend/test_catalog.py) |
| Security hardening | [SSRF protection and NetworkPolicies](https://docs.harbor.satwiksps.site/threat-model/#registered-servers-and-network-access), [restricted RBAC and encrypted Secrets](https://docs.harbor.satwiksps.site/threat-model/#secrets-and-audit-data), [non-root containers](deploy/chart/templates/) |
| Observability | [Per-server counts, failure rate, p50/p95 latency and attributed errors](https://docs.harbor.satwiksps.site/user-guide/#read-activity-and-recover-from-errors) |
| Upgrade and rollback | [Application release checks](https://docs.harbor.satwiksps.site/operations/#test-an-application-upgrade-and-rollback); [data restoration is separate](https://docs.harbor.satwiksps.site/operations/#restore-data) |

## Contributing

Start with the [contributing guide](CONTRIBUTING.md). Report security problems [privately](SECURITY.md). Reeve is released under the [Apache License 2.0](LICENSE).
