# API

The browser uses REST routes under `/api` and sends cookies with `credentials: include`. External MCP clients use Streamable HTTP at `/mcp`, authenticated with a personal bearer key or the access token of a connected app. Neither authenticates the browser management API. Application JSON keys use `snake_case`; MCP tool schemas retain the protocol's `inputSchema` field.

Application errors use `{"detail":"human readable message"}`. Unknown request fields are rejected. Credential values and passwords are never returned in resource summaries. A newly created API key is returned once by its creation endpoint.

## Request conventions

| Status | Meaning |
| --- | --- |
| `401` | Missing, expired, revoked or invalid authentication |
| `403` | Insufficient role, invalid CSRF token or disallowed browser origin |
| `404` | Requested record or invitation was not found |
| `409` | Conflicting record or state change |
| `413` | Request body exceeds 256 KiB |
| `422` | Invalid request fields or arguments |
| `429` | Request rate limit reached |
| `503` | Provider, database or password-processing capacity is unavailable |

These are HTTP API errors. A valid MCP `tools/call` request can instead return a tool result marked `isError`; clients must inspect the result as well as the HTTP status. Retrying a failed write is unsafe until its store outcome is reconciled.

## Identity and browser sessions

| Method and route | Request | Result |
| --- | --- | --- |
| `GET /api/setup` | None | `{required}`; true until the first account exists |
| `POST /api/setup` | `{code, name, email, password}` | Creates the first administrator, then `{user, csrf_token}` and a session cookie |
| `POST /api/auth/login` | `{email, password}` | `{user, csrf_token}` and a session cookie |
| `GET /api/auth/me` | None | `{user, csrf_token}` |
| `POST /api/auth/logout` | None | Revokes the current session and clears its cookie |
| `POST /api/auth/password` | `{current, new}` | Changes the password and ends the person's other sessions. `403` if the current one is wrong |
| `GET /api/invites/{token}` | None | `{email, role, expires_at}` |
| `POST /api/auth/accept-invite` | `{token, name, password}` | `{user, csrf_token}` and a fresh invited-account session |
| `GET /api/health` | None | `{status, chat_configured, store_url, gateway_url}` |

The session cookie is HttpOnly with SameSite=Lax. Authenticated browser mutations require `X-CSRF-Token`. Cookies are secure when `REEVE_PUBLIC_URL` uses HTTPS. User summaries include `id`, `email`, `name`, `role`, `created_at` and `active`.

`GET /api/health` is public configuration information. `chat_configured: true` means a provider key is present; it does not verify that the key or its quota is usable.

Successful login and invitation acceptance revoke only the browser session they replace. Invalid or used invitations leave the current session unchanged. Browser tabs refresh identity after an account change and clear the previous account's workspace state. Invitation acceptance requires a password of 12 to 256 characters; an invitation expires after two days.

## Server registry

All authenticated users can see non-secret connection summaries. Registry mutations require an administrator. Stores and MCP servers share one registry; `kind` tells them apart.

| Method and route | Behavior |
| --- | --- |
| `GET /api/servers` | Lists connection summaries and discovered tools |
| `POST /api/servers` | Creates a connection |
| `PATCH /api/servers/{id}` | Updates editable connection fields |
| `DELETE /api/servers/{id}` | Deletes a connection |
| `POST /api/servers/{id}/refresh` | Refreshes discovery |
| `PATCH /api/servers/{id}/tools/permissions` | Updates per-tool permissions |

A create request uses:

```json
{
  "name": "Example service",
  "slug": "example",
  "url": "https://mcp.example.com/mcp",
  "auth_type": "none",
  "enabled": true
}
```

`auth_type` accepts `none`, `bearer` or `header`. Supply `credential` for authenticated servers and `header_name` for custom-header authentication. The slug is immutable after creation and must match `^[a-z][a-z0-9-]{0,23}$`. A blank or omitted credential on update preserves the current value; `clear_credential: true` removes it. Public upstream URLs require HTTPS; only exact configured internal service hosts can use HTTP.

Connection summaries include `id`, `name`, `slug`, `kind`, `url`, `enabled`, `status`, `auth_type`, `header_name`, `has_credential`, `last_error`, `last_checked_at`, `store` and `tools`. `store` holds a store's `name`, `currency` and `timezone`, and is null for MCP servers. Each tool includes `name`, `description`, `inputSchema`, `permission`, `changes` (whether it can change something) and `personal` (whether it returns customer details, for store tools). Credential values are excluded.

Tool permissions are `read` or `write`. New tools default to administrator-only. To update permissions, send original upstream names:

```json
{
  "permissions": {
    "list_products": "read",
    "create_product": "write"
  }
}
```

### Stores

| Method and route | Behavior |
| --- | --- |
| `POST /api/stores` | Tries the address and keys, then creates the connection |
| `PATCH /api/stores/{id}` | Updates `name`, `url`, `enabled` or the keys |

```json
{
  "platform": "woocommerce",
  "url": "https://shop.example.com",
  "consumer_key": "ck_...",
  "consumer_secret": "cs_...",
  "team_can_read": true
}
```

`name` and `slug` are optional and default to the store's title. `team_can_read` gives members the tools that neither change the store nor show customer details; without it, every tool is administrator-only. When the store cannot be reached or refuses the keys, the response is `422` with the reason and nothing is saved.

An update that changes `url` must include both keys, and resets permissions. It returns `409` if someone else changed the store meanwhile. The other registry routes work for stores too, but `PATCH /api/servers/{id}` accepts only `name` and `enabled` for them. See [WooCommerce stores](woocommerce.md) for the tools.

## Approvals

| Method and route | Behavior |
| --- | --- |
| `GET /api/approvals?status=waiting&limit=50&offset=0` | Lists requests; `status` is `waiting` or `decided`. Members see their own |
| `GET /api/approvals/{id}` | Reads one request |
| `POST /api/approvals/{id}/approve` | `{version}`. Runs the request and returns it with its outcome. Administrators only |
| `POST /api/approvals/{id}/reject` | `{reason?}`. Administrators, or the person who asked |

A request includes `id`, `status`, `title`, `changes` (`label`, `from`, `to`), `notes`, `arguments`, `rules`, `requested_by`, `client`, `server_name`, `tool`, `created_at`, `expires_at`, `decided_at`, `decided_by`, `reason`, `answer`, `second_person`, `can_approve` and `version`. Send back the `version` you showed to the person: `409` means the request changed or was already decided. `status` is `waiting`, `running`, `done`, `failed`, `unclear`, `rejected` or `expired`. An approved request that did not work still answers `200`, with `failed` or `unclear`.

MCP clients receive a ticket from the tool they called, with `structuredContent` of `{status: "waiting_for_approval", approval_id, title, review_url}`. They call `reeve_check_approval` with `{approval_id, wait_seconds?}` for the result. It waits up to 25 seconds for an answer. The tool is listed for accounts that have at least one tool that can ask.

## Rules and alerts

| Method and route | Behavior | Access |
| --- | --- | --- |
| `GET /api/rules` | `{default, rules}` | Everyone |
| `PUT /api/rules/default` | `{effect}`: `ask` or `allow` when no rule applies | Administrator |
| `POST /api/rules`, `PUT /api/rules/{id}`, `DELETE /api/rules/{id}` | Adds, replaces or removes a rule | Administrator |
| `POST /api/rules/try` | `{rule, replaces?, days?}`. Applies a rule to past calls without saving it | Administrator |
| `GET /api/alerts` | Alert channels, without their addresses | Administrator |
| `POST /api/alerts` | `{kind, name, url}` or `{kind: "email", name, email}`. Returns a webhook's `secret` once | Administrator |
| `PATCH /api/alerts/{id}`, `DELETE /api/alerts/{id}`, `POST /api/alerts/{id}/test` | Renames or pauses, removes, or sends a test | Administrator |

```json
{
  "name": "Large refunds",
  "effect": "ask",
  "connections": [],
  "tools": ["refund_order"],
  "people": {"who": "everyone"},
  "amount": "500",
  "currency": "INR",
  "second_person": true
}
```

`effect` is `allow`, `ask` or `block`. Empty lists mean every connection, and every tool that makes changes. `people.who` is `everyone`, `members`, `administrators`, `only` or `except`; the last two need `ids`. The limits are `amount`, `daily_amount`, `percent` and `daily_calls`. They are upper bounds for `allow` and thresholds for the others. See [Rules and approvals](approvals.md) for what they mean.

## API keys and team

| Method and route | Request or result | Access |
| --- | --- | --- |
| `GET /api/keys` | Lists key records | Own keys; administrators see all |
| `POST /api/keys` | `{name, user_id?, expires_in_days?, read_only?}` returns `{key, record}` | Members create their own; administrators can select another active user |
| `DELETE /api/keys/{id}` | Revokes the key, or disconnects the app | Owner or administrator |
| `GET /api/members` | Lists user summaries | Administrator |
| `PATCH /api/members/{id}` | `{role?, active?}` | Administrator |
| `GET /api/invites` | Lists `{id, email, role, expires_at, accepted_at}` | Administrator |
| `POST /api/invites` | `{email, role}` returns invitation details and `invite_url` | Administrator |

Key records contain `id`, `name`, `prefix`, `user_id`, `created_at`, `expires_at`, `last_used_at`, `revoked_at`, `kind` and `read_only`. `kind` is `key`, or `app` for an AI client that someone signed in to; an app has an empty `prefix`, and its `expires_at` moves on while it is used. With `read_only`, tools that change something are hidden and refused, whatever the owner may do. Only creation returns the full key. `expires_in_days` takes 1 to 365; without it, the key works until someone revokes it. `last_used_at` is exact to about a minute. Issued keys use the `reeve_` prefix. The final active administrator cannot be demoted or deactivated. Invitation links must be copied and shared privately; there is no email provider.

## Signing in from AI clients

These follow the [MCP authorization specification](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization), and clients find them by themselves. They exist when `REEVE_PUBLIC_URL` uses HTTPS or `localhost` and `REEVE_APP_SIGN_IN` is on; `app_sign_in` in `GET /api/health` says whether they do.

| Method and route | Purpose |
| --- | --- |
| `GET /.well-known/oauth-protected-resource/mcp` | Names Reeve as the place to sign in for `/mcp`. A `401` from `/mcp` points here |
| `GET /.well-known/oauth-authorization-server` | Lists the addresses below and what they support |
| `POST /oauth/register` | Registers a client that has no metadata document of its own |
| `GET /oauth/authorize` | Starts signing in. Needs PKCE with `S256` |
| `POST /oauth/token` | Exchanges a code or a refresh token |
| `POST /oauth/revoke` | Lets a client disconnect itself |

Client metadata documents are supported and preferred over registration. Clients can be public or use a secret. There are no scopes: access follows the person's role, the rules and what they chose. Errors from these routes use the OAuth format, `{"error", "error_description"}`.

The console settles a request with two routes of its own, for a signed-in person:

| Method and route | Request or result |
| --- | --- |
| `GET /api/connect/{id}` | `{client_name, verified_host, sends_to, local}` |
| `POST /api/connect/{id}` | `{approve, read_only?}` returns `{redirect_url}` |

A request can be decided once, within ten minutes.

## Overview

`GET /api/overview` returns what the first page of the console shows. `days` is 7 to 90, by default 7, and `zone` is a time zone name such as `Asia/Kolkata`, by default UTC. Days start at midnight in that zone.

| Field | Meaning |
| --- | --- |
| `days` | `{date, changes, lookups}` for each day, oldest first, counting calls that succeeded |
| `changes`, `lookups` | The totals of those days |
| `blocked`, `failed` | Calls that were denied, and calls that ended in an error or timed out |
| `turned_down` | Requests for approval that someone else refused |
| `recent` | The latest six changes: `{id, timestamp, title, user_name, client, outcome, rule, approved_by, error}` |
| `setup` | For administrators: whether there is a client, a rule and a team yet |

Members see numbers about their own calls.

## Activity

`GET /api/audit` returns `{items, total}` and accepts these query parameters:

| Parameter | Meaning |
| --- | --- |
| `limit` | Page size, default 50; allowed range 1 to 200 |
| `offset` | Non-negative offset, default 0 |
| `outcome` | Exact outcome, such as `success`, `error`, `denied` or `pending` |
| `changes` | `true` for calls that make changes, `false` for look-ups |
| `server_id` | Upstream filter |
| `user_id` | User filter for administrators |

Members always see only their own records. Entries include the originating user, server and tool names, timestamp, duration, outcome, error and request ID. `client` is the name of the key or app that was used, or `Reeve chat`. Changes also have a `title` in words, the `amount`, `currency` and `percent` that rules use, the deciding `rule`, and `approval_id` and `approved_by`. The outcome `waiting` means the call became a request for approval; its run is an entry of its own.

`GET /api/audit/summary` aggregates the same audit trail without pagination or an outcome filter:

| Query parameter | Meaning |
| --- | --- |
| `window` | `1h`, `24h` or `7d`; defaults to `24h` |
| `server_id` | Optional upstream ID, at most 36 characters |
| `user_id` | Optional administrator user filter, at most 36 characters; members remain scoped to themselves |

The response contains `window`, UTC `from` and `to`, `scope` (`team` or `self`), effective `user_id`, selected `server_id`, `totals` and `servers`. The window includes calls whose start timestamp is at or after `from` and before `to`. Only connections with matching calls appear in `servers`. Each group includes `server_id`, `server_name`, `server_deleted` and the same metrics as `totals`:

| Metric | Meaning |
| --- | --- |
| `calls`, `outcomes` | Total attempts and counts for `success`, `tool_error`, `error`, `timeout`, `pending`, `waiting`, `denied`, `invalid_arguments`, `cancelled` and `other` |
| `completed_calls`, `failed_calls` | Completed outcomes are success, tool error, connection error and timeout; failures exclude success |
| `failure_rate` | `failed_calls / completed_calls`, from 0 to 1; `null` with no completed calls |
| `latency_samples` | Completed calls with a recorded non-negative duration |
| `p50_latency_ms`, `p95_latency_ms` | Linearly interpolated percentiles of those durations; `null` with no samples |

Latency covers the gateway call, including queueing, connection setup and tool execution, rather than upstream processing alone. Denied, invalid, cancelled, pending and unknown outcomes do not enter the failure denominator or latency population. Overall percentiles use all eligible observations, not an average of connection percentiles.

Groups retain their stable upstream IDs through renames and deletion. A current registration supplies its name; a removed registration uses its latest matching audit name and sets `server_deleted`. A null ID forms an `Unattributed` group. A query with no matching calls returns zero calls with null rate and latency. Missing authentication returns `401`, invalid parameters return `422`, and a database failure returns sanitized `503` detail with `Retry-After: 1`.

## Chat

`POST /api/chat` accepts:

```json
{
  "messages": [
    {"role": "user", "content": "What products are in the store?"}
  ]
}
```

Roles are `user` or `assistant`, and the last message must be from the user. A request accepts up to 30 messages, 16,000 characters per message and 40,000 characters in total.

The response contains `message` and `tool_calls`. Tool calls include `name`, `arguments`, `result`, `is_error` and `duration_ms`. A call that waits for approval also returns `confirmation` with `id`, `summary`, `tool_name`, `arguments`, `changes`, `notes`, `version` and `can_approve`.

Send `POST /api/chat/confirm` with `{id, version, approve}` to decide without leaving the conversation. It follows the same rules as [approvals](#approvals), only for requests of the signed-in user, and answers with a chat response. The request stays in **Approvals** until someone decides.

Responses are not streamed. Missing Gemini configuration produces a `503` error. Chat history is supplied by the browser on each request, not stored as a server-side conversation.

Provider quota errors return `429` with `Retry-After` in seconds. Each copy of Reeve shares that cooldown across its chat users, using a structured provider hint or a 60-second fallback, capped at 24 hours. It checks the cooldown before each model request and does not automatically retry `429`. The guard is neither a distributed quota counter nor a guarantee that provider quota will be available afterward. At most three chat requests run concurrently; excess requests receive `503` with `Retry-After: 1`.

Provider timeouts return `504` if no tool result is available. If a read has already returned a result, a later provider or overall chat timeout returns `200` with the available `tool_calls` and a message explicitly marking the answer as incomplete. It does not repeat tool calls. Empty, incomplete or blocked model responses return `502` without executing their proposed tools.

## Request limits

Each caller may use its whole allowance at once, and earns it back evenly over a minute. Copies of Reeve count together:

| Request | Limit and identity |
| --- | --- |
| Login | 10 per source IP |
| First-time setup | 10 per source IP |
| Invitation lookup | 30 per source IP |
| Invitation acceptance | 10 per source IP |
| `POST /api/chat` | 12 per user |
| Authenticated MCP requests | 120 per user, shared across that user's keys |

Exceeding a limit returns `429` with `Retry-After`. These limits are separate from Gemini's provider quota, which applies to the configured project. See [security](threat-model.md#resource-limits-and-failures) for capacity and client-IP boundaries.

## Service interfaces

| Service | Port | Entry point | Health routes |
| --- | --- | --- | --- |
| Reeve | 8080, or `PORT` | `python -m reeve` | `/health/live`, `/health/ready` |
| Sample MCP service | 8001 | `python -m upstreams.server` | `/health/live`, `/health/ready` |

The sample services in `upstreams/` serve MCP at `/mcp`. `UPSTREAM_KIND` selects `policies` or `shipping`, and `UPSTREAM_TOKEN` is required.

Readiness of Reeve checks PostgreSQL. A store that is down is reported by its connection and by tool calls, and never restarts Reeve.

Tool-call guards use `X-Reeve-Read-Only` and `X-Reeve-Target`. A read-only header set to `true` rejects write tools. A target that no longer matches the reviewed connection, schema and permissions is denied and audited.

See [Configuration](configuration.md) for environment variables.
