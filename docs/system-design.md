# Architecture

Reeve gives a team one Model Context Protocol (MCP) gateway to its store and other tools. People use dashboard chat or an external MCP client. The gateway applies the same identity, tool permissions and audit rules to both paths.

## Technology stack

| Layer | Technology and responsibility |
| --- | --- |
| Console | React 19, TypeScript and Vite; browser sessions, connection management, chat and Activity |
| Application | Python 3.12 and FastAPI; identity, registry, chat orchestration and management API |
| MCP | Official Python SDK; Streamable HTTP gateway and clients |
| Chat | Google Gen AI SDK and Gemini; tool selection and response generation |
| Application data | PostgreSQL, SQLAlchemy and Alembic migrations |
| Stores | Built-in WooCommerce connection over its REST API |
| Sample store | Optional: WordPress, WooCommerce and MariaDB, with two sample MCP services |
| Deployment | One container image and PostgreSQL, started with Docker Compose |
| Documentation | MkDocs with Material; built as a static site |

Dependency lockfiles and container definitions record exact versions. See [development](development.md) for the source map and [configuration](configuration.md) for settings.

## Design decisions

| Decision | Alternatives considered | Reason |
| --- | --- | --- |
| One FastAPI service for identity, registry, gateway, chat and audit | Separate management API and gateway services | One team and one replica do not need independent scaling. A single process shares the session check, permission check and audit code across the console API, `/mcp` and chat. A split would add an internal API with its own authentication. The modules (`reeve/gateway.py`, `reeve/chat.py`) are separable if that changes. |
| Store connections run inside Reeve | A separate MCP service per store; WooCommerce's own MCP tools | A service per store is one more thing to deploy, secure and upgrade, and it hides from Reeve what a call means. Built in, Reeve knows which tools change something, which reveal customers and whether a failed call reached the store. WooCommerce's own tools need a plugin, cover one store and follow WordPress roles; they still work as an ordinary MCP server. |
| WooCommerce REST API for stores | WP-CLI; SQL against MariaDB | REST applies WooCommerce's own validation, hooks and stock rules, and works over the network with a scoped key. WP-CLI would need a shell on the store's server for every call. SQL would bypass WooCommerce's rules, and its schema is not a stable interface. |
| Public tool names `slug__name_hash` | Server prefix only; opaque IDs | A prefix alone can still collide after names are sanitized and shortened. An eight-character hash of the original name keeps aliases unique and stable, and the readable part helps people and models. Aliases stay within 60 characters. |
| SHA-256 for API keys, Argon2 for passwords | Argon2 for both | Keys are 256-bit random values, so a fast hash is not guessable, and every MCP request must look one up. Argon2 costs 64 MiB per check and would sit on that path. Passwords are low-entropy, so they need a slow hash. |
| Reeve signs people in to AI clients itself | An external identity provider; personal keys only | The MCP specification expects a client to discover where to sign in. An outside provider would be one more service to run before the first call, and it would not know a person's role in Reeve. Keys remain for scripts and for installations without HTTPS. |
| A connected app is a row in the keys table | Separate accounts and permissions for apps | Role checks, rules, approvals, Activity and revoking were already built around a key. An app gets all of them without a second path that could behave differently. Its short-lived tokens are in a table of their own. |
| Credentials encrypted in PostgreSQL, in the same row as their connection | A Kubernetes Secret; a separate secrets manager | Earlier versions used a Kubernetes Secret. Saving a connection then meant two writes that could succeed separately, every tool call waited on a lock and an API request, and Reeve could only run on Kubernetes. One row makes a change atomic, and a call reads the address, revision and credential together. The cost is that the secret key must be backed up apart from the database. |
| A setup code printed in the log | An open first-run page; a default password; credentials in environment variables only | An open page lets whoever finds a new installation first take it over, and default passwords tend to stay. Reading the log proves access to the server. The code is derived from the secret key, so nothing is stored and every copy prints the same one. |
| One image that serves the API, the MCP endpoint and the console | Separate web server for the console | One process and one address remove cross-origin rules and a proxy from every installation. The console is about 150 KB compressed, so serving it costs little. |
| PostgreSQL as the only dependency | SQLite for small installations; Redis for shared limits | One database to support, test and back up. Row locks and advisory locks cover coordination between copies. |
| Gemini for chat, kept optional | Other hosted providers; a local model | A free tier lets people try chat without paying, and the provider is confined to `reeve/chat.py`. The gateway, keys and external clients work without any model key. |

## Components

An upstream is a connected store or MCP server. The gateway is the shared entry point that authenticates clients, applies permissions and routes their calls.

```mermaid
---
config:
  flowchart:
    useMaxWidth: false
  theme: base
  themeVariables:
    primaryColor: "#e8ece4"
    primaryBorderColor: "#136b69"
    primaryTextColor: "#121517"
    lineColor: "#545d56"
---
flowchart TB
    accTitle: Reeve service architecture
    accDescr: The console and external clients reach the FastAPI application and MCP gateway. The gateway stores identity, encrypted credentials and activity in PostgreSQL and routes tools to connected stores and MCP servers. Chat optionally uses a model provider.
    UI[React console] -->|Session cookie| API[FastAPI and MCP gateway]
    CLI[External MCP client] -->|Bearer key| API
    API --> PG[(PostgreSQL)]
    API -->|REST with the store's key| STORE[WooCommerce stores]
    API -->|Connection credentials| MCP[Other MCP servers]
    API -.->|Optional| LLM[Model provider]
```

FastAPI serves the console's static files and contains the identity, registry, gateway, chat and audit modules in one process. PostgreSQL stores users, hashed keys, sessions, invitations, connections with their encrypted credentials, tool catalogs, permissions, rules, approvals and audit records. Chat calls the model provider from FastAPI and executes tools through the gateway.

### Compose services

| Service | Reachable from | Stores |
| --- | --- | --- |
| `reeve` | Your computer on port 8080, or the internet through `caddy` with `compose.https.yaml` | The generated secret key, in the `reeve-data` volume |
| `postgres` | Other Compose services only | Everything else, in `postgres-data` |
| `caddy` (HTTPS setup) | Ports 80 and 443 | Certificates, in `caddy-data` |

The Reeve container runs without root, with a read-only file system, no Linux capabilities and `/data` as its only persistent path.

The sample store adds WordPress with MariaDB, connected like any other store, and two small MCP services. The policies and shipping services answer from fixed sample rules and connect to no carrier. Their source is in `upstreams/`.

## One tool execution path

An external client sends its personal API key, or the access token it got by [signing someone in](#signing-in-from-an-ai-client), to `/mcp`. Middleware authenticates every request against the database, including requests on an existing MCP transport. The handler resolves the public tool alias, checks the server is enabled, applies the user's role, validates the JSON arguments and calls the original tool through the official Python SDK.

```mermaid
sequenceDiagram
    accTitle: One external tool call
    accDescr: The gateway authenticates the key, resolves the alias, records a pending audit row, checks permissions, validates arguments, loads the upstream credential and calls the upstream. It validates the result, finishes the audit row and replies.
    autonumber
    participant C as MCP client
    participant G as Gateway /mcp
    participant P as PostgreSQL
    participant U as MCP server
    participant W as Store
    C->>G: tools/call with alias and arguments, Bearer user key
    G->>P: Look up key hash, load user and role
    G->>G: Resolve alias to server and original tool name
    G->>P: Insert audit row as pending
    G->>G: Check server enabled and role permits the tool
    Note over G: Per-upstream slot and tool deadline start
    G->>G: Validate arguments in the schema worker
    G->>P: Read address, revision and encrypted credential
    G->>G: Decrypt the credential in memory
    G->>U: tools/call with original name and server credential
    U->>W: Signed REST request
    W-->>U: JSON response
    U-->>G: Tool result
    G->>G: Validate result, redact credential
    G->>P: Finish audit row with outcome and duration
    G-->>C: Result, or a clear error
```

The user's key never leaves the gateway. Steps 6 to 13 run under the tool deadline, so a slow or dead upstream ends as a timeout for that call only. The revision check stops a call that waited from using a connection an administrator has since changed.

Dashboard chat uses a short-lived, signed delegation token bound to the verified dashboard session. The gateway checks that session and the user's current role for each delegated call. Browser-supplied user IDs never establish identity. The chat module uses an HTTP MCP client for execution, so the same gateway authorization and audit code applies. The LLM and browser never receive upstream credentials.

The chat loop disables automatic SDK function execution. It presents permitted tools, receives function calls, sends them through the MCP gateway like any other client, and supplies results back to the model. When the gateway answers with a ticket instead of a result, chat shows the request as a card. A bounded number of rounds, calls, output bytes and concurrent requests limits resource use.

```mermaid
sequenceDiagram
    accTitle: Dashboard chat acting as the signed-in user
    accDescr: The chat module lists tools permitted for the user, sends them to Gemini, and executes each function call through the gateway with a signed delegation token. The gateway's rules decide whether a call runs or waits for a person.
    participant B as Browser
    participant A as Chat module
    participant M as Gemini
    participant G as Gateway /mcp
    B->>A: POST /api/chat with session cookie and CSRF token
    A->>A: List tools permitted for this user
    A->>M: Conversation and permitted tool declarations
    M-->>A: Function call
    A->>G: tools/call with a 5-minute delegation token for this session
    alt The rules allow it
        G-->>A: Result, audited under the user
        A->>M: Function result
        M-->>A: Answer
        A-->>B: Answer and the tool calls made
    else A person has to decide
        G-->>A: Ticket with an approval ID
        A-->>B: Card with the values before and after
        B->>A: Approve
        A->>G: Run the saved request, once
        G-->>A: Result
        A-->>B: Result
    end
```

### Large tool catalogs in chat

Small catalogs go directly to Gemini. If the permitted catalog exceeds 40 tools or 48 KiB of serialized function declarations, chat starts with one internal `reeve_search_tools` function. These are Reeve's application budgets, not Gemini's advertised limits.

Search ranks the permitted tool names, server names and descriptions locally. It returns at most five matches and enables their complete schemas for the next model round. A new search replaces the selection; pagination and query refinement let the model reach later tools without accumulating the whole catalog. A schema that cannot fit is reported explicitly and remains unavailable in chat. It is never truncated to make execution possible.

Every selected schema is bound to its upstream revision, destination and permissions. Chat refreshes the identity before discovery and execution, rejects changed targets, and applies the same rules. Search requests share the existing 12-function-call and eight-round limits. Discovery inspects a catalog; only actual gateway calls create tool-execution audit records.

External MCP clients still receive the ordinary tool list, paginated at 100 entries, and invoke the original public aliases. They control their own model context. The standalone reference agent follows all pages but reports an explicit error above its smaller 40-tool/48-KiB model budget.

## Rules and approvals

Rules apply in one place: inside the gateway, after permissions and argument checks, with the connection already open. Every client passes through there, including the built-in chat.

```mermaid
sequenceDiagram
    accTitle: A change that needs approval
    accDescr: The gateway previews the change, applies the rules and saves a request. The client gets a ticket. An administrator approves in the console. The gateway checks that nothing changed, makes the call once and keeps the result, which the client fetches.
    participant C as MCP client
    participant G as Gateway
    participant S as Store
    participant P as Person in the console
    C->>G: refund_order
    G->>S: Read the order
    G->>G: Preview, facts, rules: ask
    G-->>C: Ticket, nothing has changed
    G->>P: Alert and Approvals page
    P->>G: Approve the version on screen
    G->>S: Read the order again
    G->>G: Same as reviewed?
    G->>S: Refund, once
    G-->>P: Result
    C->>G: reeve_check_approval
    G-->>C: Result
```

| Decision | Alternatives considered | Reason |
| --- | --- | --- |
| Answer with a ticket, and let the client ask for the result | Keep the call open; MCP elicitation | People take minutes or hours, and connections do not last that long. Elicitation needs support in each client and asks the person at the keyboard, who is not always the one who may decide. Any client can call a second tool. |
| Reeve makes the approved call | Let the client repeat it with a permit | A client could change the arguments, repeat the call or never come back. The person approves saved arguments, and those run. |
| The strictest rule wins | First match in an ordered list | Order is easy to get wrong: "ask above 500" placed before "block above 5,000" would never block. Without an order, a new block rule always holds. |
| Rules see facts, not arguments | Expressions over arguments | Amount, percentage and count mean the same for every tool, are easy to check, and can be kept in Activity. That allows trying a rule on past calls without storing customer data. |
| Ask when no rule applies | Allow | A new tool or a forgotten case should reach a person, not the store. |

**Previews.** Every built-in tool that changes a store has a second function that takes the same arguments, runs the same checks and describes the result. An impossible request is refused before anyone is asked. A test fails if a tool has no preview. Tools of other MCP servers show their name and arguments, because Reeve cannot know what they do.

**Running once.** Approving moves a request from waiting to running in one locked step. Whoever loses that race gets a conflict. If the copy stops half way, the request ends as unclear and is never run again. Combined with [checks in the store tools](#built-in-stores), a refund is paid at most once even when an answer gets lost.

**Daily totals** come from Activity. A call saves its amount before the rules are applied, so of two simultaneous calls at least one sees the other. Both may then ask, but they cannot both slip under a limit.

**Alerts** are saved in the same transaction as the request and sent by the copy that runs the background jobs. A restart loses none, and a slow receiver delays nobody. A message can arrive twice if a copy stops right after sending it.

## Discovery, routing and failures

Public tool names combine an immutable server slug, a readable original tool name and a short hash of the original name. Discovery rejects a catalogue if two original names still produce the same alias. The mapping is resolved explicitly; the gateway does not trust a client-supplied destination URL. Aliases fit within 60 characters. The policies and shipping services both expose `search`, so aliases must distinguish tools with identical original names. JSON Schema validation has no remote or filesystem reference resolver; only in-document references are permitted.

Each upstream's tool catalogue is refreshed independently under a timeout. Tool listing reads the stored catalogues and applies live enabled and permission settings, so it does not wait for a dead upstream. A failed refresh retains the last known catalogue and marks the server Unreachable. Calls return clear failures and other services continue working. Disabled servers disappear from discovery immediately. Clients that cache their tool list need a refresh; direct calls using stale names are still rejected. The SDK advertises zero cache TTL. Clients must refresh discovery after a connection or permission change rather than relying on push notifications.

Execution has per-upstream concurrency limits and an overall deadline. Untrusted schema work runs in one reusable subprocess. Starting the process and importing its validator have a separate five-second readiness limit; each untrusted validation operation retains a two-second execution deadline. Timeout or cancellation kills and reaps the worker. Input is capped at 512 KiB, 64 nesting levels and 20,000 JSON nodes. Linux deployments also restrict the worker's address space. Startup, queueing and execution remain subject to the surrounding tool or discovery deadline, and ordinary API requests do not wait on the worker.

Writes are not automatically retried. Any failure after write dispatch can mean the store committed a mutation before the response was usable, so the response and audit record advise reconciling state before retrying. A unique SKU helps reconcile product creation; exactly-once delivery is not guaranteed. [Built-in store tools](#built-in-stores) know whether they sent a change, so they give this warning only when it applies.

Upstream calls bypass the MCP client's automatic output-schema validation and retry behavior. The gateway validates successful structured results against the reviewed output schema in the same bounded worker used for input validation. A malformed or expensive output schema cannot occupy the API event loop. Tools must return a completed result; interactive continuations are reported as unsupported.

Chat shares a provider-rate-limit cooldown across the users of one copy. It honors structured retry hints and rejects excess concurrent requests immediately. The only automatic model retry is one explicit provider `503`; it retries that generation request without repeating completed tool calls. A quota error never triggers account switching or a write retry. See [provider rate limits](user-guide.md#provider-rate-limits) for user-facing recovery steps.

Password hashing and verification share two non-queueing slots. Each Argon2 operation retains its 64 MiB memory cost; excess requests receive 503 with Retry-After instead of allocating another hash. Rate-limit bucket updates are synchronized across authentication threads. The limits keep concurrent hashing within a 512 MiB container, which CI checks against the built image.

PostgreSQL connections and pool acquisition have five-second limits. Queries have a 15-second statement limit and a five-second lock-wait limit; TCP failure detection is configured on connections. MCP authentication and rejected-call auditing use bounded worker threads. The liveness route uses no database or worker-thread capacity, while readiness requires PostgreSQL. Database failures return a sanitized `503` response. Some request paths still use synchronous database queries, so the service does not promise uninterrupted responsiveness during every database failure.

Every authenticated tool attempt creates an audit row before dispatch and finishes it with duration and outcome. Denied calls and recognizable revoked-key attempts retain user attribution. Audit records contain server/tool snapshots, not customer addresses or raw order payloads. A process crash can leave a pending record; it must not be reported as success.

## Signing in from an AI client

```mermaid
sequenceDiagram
    accTitle: An AI client connects by signing a person in
    accDescr: The client is refused at the MCP endpoint and told where to sign in. It opens Reeve in a browser with a code challenge. The person signs in and agrees. The browser returns a one-time code, which the client exchanges for tokens.
    autonumber
    participant C as AI client
    participant R as Reeve
    participant B as Person's browser
    C->>R: Request to /mcp without a token
    R-->>C: 401 with the address of the resource metadata
    C->>R: Read the resource and authorization server metadata
    C->>B: Open /oauth/authorize with client ID, return address and code challenge
    B->>R: Follow it
    R->>R: Read who the client is, check the return address, save the request
    R-->>B: Consent page, after signing in
    B->>R: Agree, with session cookie and CSRF token
    R-->>B: Return address with a one-time code
    B->>C: The code
    C->>R: Exchange the code and its verifier at /oauth/token
    R-->>C: Access token for an hour, refresh token
    C->>R: tools/call with the access token
```

The MCP Python SDK parses and checks the protocol messages. `reeve/oauth.py` decides who a client is, keeps the requests and issues tokens, and `reeve/oauth_routes.py` connects the two. Everything between the steps is in PostgreSQL, so each request can reach a different copy of Reeve.

A client identifies itself by the address of a document it publishes, or registers first. Reeve reads such a document only when someone starts to connect, and keeps it for as long as its headers allow, up to an hour. Refreshing a token does not need it, so an outage at the client's site does not disconnect anyone.

Two requests can bring the same code at the same moment. An update of the request's row makes the second one wait, and it then finds that the code was used. A refresh token may be repeated for a minute, because a client whose connection broke cannot know whether its request arrived.

The [security model](threat-model.md#apps-that-sign-people-in) covers what this does and does not protect against.

## Credentials

Random user API keys are shown once and stored as SHA-256 hashes. Their entropy makes a fast hash appropriate; human passwords use Argon2. Dashboard sessions are opaque random tokens with hashed storage, HttpOnly cookies and CSRF protection.

Accepting an invitation signs in as the account and role recorded on that invitation. Acceptance and password login revoke the browser session they replace before issuing a fresh cookie. Other browser profiles retain their independent sessions. Tabs within one profile refresh their identity and discard the previous account's workspace state when an account changes.

Connection credentials are encrypted with AES-256-GCM before they reach the database. The key comes from `REEVE_SECRET_KEY` through HKDF, separately from the key that signs sessions. Each value is bound to its connection, so a ciphertext copied to another row does not open, and it records which key sealed it, so an installation can [change its key](operations.md#change-the-secret-key). Values are decrypted in memory for a single call. The console and API report only whether a credential exists.

An administrator's edit locks the connection's row, checks that the administrator still has access, and saves the address, credential and permissions in one transaction. Changing the address clears the tool list and permissions, because it is a new trust decision.

A new installation offers setup until its first account exists. Unattended installations can provide the administrator and connections through the environment; those are read once, so later starts never bring back something an administrator deleted.

## Built-in stores

`reeve/stores/` turns a store's API into tools. Each tool is a Python function: its signature becomes the input schema and its docstring the description, so what a model reads cannot drift from what runs. The gateway treats a store like any other upstream, with the same permission checks, call slots, deadlines and Activity.

**Connecting.** Reeve reads WordPress's public index for the store's title, time zone and address, then uses the key to read the currency. Nothing is saved until both succeed. The answers are kept with the connection, because every call needs them. A working store is checked every five minutes rather than every few seconds, since each check starts WordPress.

**Signing in.** Over HTTPS, WooCommerce takes the key and secret with each request. When WordPress does not notice that its visitors use HTTPS, which happens behind some proxies, it accepts only OAuth 1.0 signatures; Reeve finds this out while connecting. Signatures are calculated for the address WordPress knows itself by, which can differ from the one Reeve connects to.

**Changing things once.** WooCommerce's API has no idempotency keys, so a refund whose answer got lost cannot simply be repeated. Three measures work together:

1. The request carries the value it expects to replace: the amount refunded so far, or the current stock. Reeve compares it before changing anything. WooCommerce records a refund before it contacts the payment provider, so even one still in progress is visible.
2. A lease in PostgreSQL, one per order or product, makes changes take turns across copies of Reeve. After an unclear result it is kept until it runs out, 60 seconds after the change began, which covers a request that is still on its way.
3. Stock is changed by the difference, not to a total. A sale between the check and the change is kept.

Reeve could instead have searched for a hidden marker on each refund. That finds a refund that worked but proves nothing when there is none yet, so the caller would still have to wait.

**Refund amounts.** A refund with items is spread over the lines and each of their taxes in proportion, and units lost to rounding go to the parts that lost the most, so the parts always equal the amount. Without this, WooCommerce's tax reports would not show the refund. Newer versions can calculate it themselves; doing it here keeps older stores correct.

**What is kept.** Results contain only named fields. Orders leave out the customer, and Reeve does not even request those fields from the store. Activity records Reeve's own wording for a failure, and the store's message goes only to the caller.

Amounts are decimal strings and Python Decimal values, never floating point, until the refund request itself, whose format requires numbers.

## Starting, upgrading and scaling

Reeve waits up to a minute for PostgreSQL, then applies its migrations under an advisory lock, so copies that start together take turns. A wrong password or database name stops startup at once instead of waiting.

### Several copies

Copies share nothing but the database, and coordinate through it in three ways:

- **Row locks** serialize edits to one connection or member, and decisions about one approval.
- **Rate limits** store one number per caller: the moment at which it would have used up its allowance. A request moves that moment forward in a single `INSERT ... ON CONFLICT` statement, or is refused. There is no list of past requests to keep, and no gap between checking and counting. Callers are stored as hashes, in an unlogged table, because losing these numbers in a crash costs nothing.
- **A lease** decides which copy checks connections, sends alerts and deletes old records. The holder renews it every 15 seconds and it lasts 45. A copy that shuts down gives it up at once. The same mechanism makes [refunds and stock changes](#built-in-stores) take turns.

All three use the database's clock, so copies on servers with different clocks agree. A lease row works through connection poolers, which session-level advisory locks do not. A copy that stalls past its lease could briefly overlap with its successor, so the jobs are written to be harmless when repeated.

Call slots, chat slots and password checks stay per copy, because they protect that copy's memory and connections.

Migrations only move forward. Going back to an earlier version means restoring a backup.

## References

- [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/)
- [WooCommerce REST API](https://developer.woocommerce.com/docs/apis/rest-api/)
- [MCP specification](https://modelcontextprotocol.io/specification/latest)
