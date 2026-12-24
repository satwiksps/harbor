# Security model

Reeve protects dashboard sessions, API keys, the access of signed-in apps, connection credentials, the model provider key and store data. Its main boundary is between a member and an administrator. It also treats registered MCP servers and their tool descriptions, schemas and results as untrusted input.

Whoever operates the server is trusted: the secret key and the database together reveal every saved credential. A compromised Reeve process can use the credentials it holds. Reeve is designed for one team and its stores, not mutually isolated tenants.

## Identity and permissions

Members can use tools explicitly classified as read operations. Administrators can use all registered tools and manage connections, permissions and accounts. Unknown tools default to administrator-only until reviewed.

The same permission check filters MCP discovery and rejects direct calls. Hiding a button or tool name is not the authorization boundary. Database authentication runs on each request, including requests on an existing transport, so revoked keys and role changes take effect on the next request. An operation already dispatched may still finish.

Members see their own Activity and keys. They can read any store records exposed by their permitted tools; Reeve does not provide per-customer or per-order access rules. Built-in store tools keep customers' names, contact details and addresses in three tools of their own, which stay with administrators unless one grants them. An order search accepts a name or email, so it can confirm that a known person ordered.

Dashboard sessions use opaque tokens stored as hashes, HttpOnly cookies, origin checks and CSRF protection. Passwords use Argon2. Changing one signs out every other browser. API keys have sufficient random entropy for SHA-256 storage and are shown in full only when created.

## Apps that sign people in

An AI client can connect by sending a person to Reeve to sign in, following the MCP authorization specification (OAuth 2.1). Reeve issues the tokens itself. It offers this only over HTTPS or on `localhost`.

**Who is asking.** A client can use the address of a document it publishes as its identity, as Claude, ChatGPT and VS Code do. Reeve reads the document from that address and shows its host as confirmed. It is fetched like any other outside address: HTTPS only, no private networks, no redirects, at most 16 KB and five seconds. Other clients register themselves, and what they claim proves nothing. The page says so and names the host that receives the answer.

**Where the answer goes.** Only to an address the client listed, compared exactly. It has to use HTTPS, be on the person's own computer, or open an installed app, as Cursor's does. For programs on the person's own computer the port may differ, because they use whichever is free. Any program on that computer could listen there, so the page asks people to continue only if they just started this themselves.

**What a stolen piece is worth.**

- An authorization code works once, for one minute, and only together with a secret that never leaves the client (PKCE with S256). A second use of the code ends the access that came from it.
- An access token works for one hour, only at this installation's `/mcp` address. It cannot open the console or its API, so it cannot approve anything or create keys.
- A refresh token is replaced each time it is used. If an old one appears again after more than a minute, someone has a copy, and Reeve ends the whole connection. The person has to sign in again.

Reeve stores only hashes of codes and tokens. Every call looks up the token, the app, the person and their role, so disconnecting, deactivating someone or changing a role applies to the next request.

**What remains.** Someone who is talked into connecting a hostile app gives it their access, within their role and your rules. Changes that need approval still do. Administrators see all connected apps in **AI clients** and can disconnect any of them. Setting `REEVE_APP_SIGN_IN` to `false` turns signing in off and leaves personal keys.

## Rules and approvals

The model chooses tools; the gateway decides whether they run. [Rules](approvals.md) are applied inside the gateway, after the permission check and right before a call is made, so no client can go around them. The built-in chat uses the same path as every other client. Without a matching rule, a change waits for a person.

What a person approves is what runs. The exact arguments are stored with the request, and Reeve makes the call itself. Before it does, it reads the current values again and stops if they differ from what was reviewed, or if the connection, tool, permission or rules changed. An approval works once: starting it is a single step in the database, so two administrators, or two copies of Reeve, cannot run it twice.

Only a browser session with an administrator's account can approve, and the request must carry that session's anti-forgery token. API keys, connected apps and other MCP clients have no way to approve. A client that runs on an administrator's own computer with control over their browser is outside this protection.

A request runs with the access of whoever asked for it. Revoking their key, disconnecting the app, deactivating them or taking away the tool stops a request that was approved too late.

One account can have at most 25 requests waiting, so a runaway client cannot bury the others. Alerts leave out arguments, and webhook addresses are stored encrypted, because anyone who has one could post to it.

Untrusted descriptions or results may influence a model. Role checks, rules, approvals and credential isolation limit the consequences, but cannot prevent a user from approving an unwanted authorized action. Neither the model nor the browser receives upstream credentials.

Assistant Markdown disables raw HTML, rejects unsafe link schemes and renders remote images as links rather than fetching them. User messages and displayed tool data remain escaped text. External clients are responsible for their own rendering.

## Registered servers and network access

Public upstreams must use HTTPS. URL validation blocks private, loopback, link-local and cloud metadata destinations except exact operator-configured internal hosts. DNS is checked at connection time, connections use the validated numeric address and redirects are blocked.

Each upstream receives only its configured server credential. User API keys and session cookies are never forwarded. An upstream can see its own credential and the arguments of authorized calls, so register only services appropriate for that data.

With Compose, only Reeve (or Caddy, in the HTTPS setup) is published. The database is reachable from other Compose services and nowhere else. Containers on the same Compose network can reach each other, so run MCP servers you do not trust on another network.

## Resource limits and failures

Tool and discovery calls have deadlines, output limits and per-upstream concurrency limits. Untrusted schemas accept only in-document references and run in a killable worker. Validation has a two-second execution deadline, a separate five-second process readiness limit, structural input limits and a Linux memory limit. Both deadlines remain within the enclosing operation's timeout.

Password hashing has two shared, non-queueing slots. Excess requests receive a temporary capacity error instead of allocating another Argon2 operation. Sign-in, setup, connecting apps and gateway traffic have rate limits that count across every copy of Reeve. Forwarded addresses are believed only from `REEVE_TRUSTED_PROXIES`, so clients cannot choose their own. Users behind the same NAT can still share a bucket.

These controls bound ordinary application work; they do not protect against a distributed attack from many addresses. Put a service made for that in front of a public installation if you expect one.

Writes are not automatically retried. A response can be lost after the store commits an operation. Reconcile the store state before retrying; a unique SKU helps identify a product creation but does not guarantee exactly-once delivery.

Refunds and stock changes in a built-in store state the value they expect to replace, and take turns per order or product across every copy of Reeve. A repeat of a change that went through is therefore refused. This does not cover someone changing the same order in WooCommerce at the same moment.

## Store keys

A WooCommerce key acts as the WordPress user it belongs to, for everything that user may do through the API. Reeve only offers the tools it lists, but whoever obtains the key is not limited to them. Give Reeve its own key, choose **Read** if nothing should change, and revoke it in WooCommerce if you suspect a leak.

Keys are sent only to the store's own address, over HTTPS. Reeve refuses redirects, asks for the keys again when the address changes, and signs requests instead of sending the secret when a store does not use HTTPS, which is possible only for hosts you allowed. The store's own error messages go to the person who made the call and are left out of Activity, because they can contain customer data.

## Secrets and audit data

Connection credentials are encrypted with AES-256-GCM and stored with their connection. A copy of the database alone does not reveal them. A copy of the database and the secret key does, so keep their backups apart. Encryption does not protect against someone who controls the running server.

A new installation can only be claimed with the setup code from its log. Attempts are rate limited, and the code is worthless once an account exists.

Audit records identify the originating user, server, tool, duration and outcome without storing raw customer order payloads. Credential redaction covers raw and JSON-escaped values; invitation query strings are excluded from access logs and referrers. Local credentials, backups and runtime reports must remain outside source control.

## Threat scenarios

### A member uses a tool backed by a shared credential

The member authenticates with their own key. The gateway allows the call only if the tool is classified as a read operation, and only then attaches the server's credential. The member gets exactly what the permitted read tools return, such as orders and products, and nothing more:

- They never see the credential. It is not sent to the browser or the client, and it is redacted from discovery data and results.
- They cannot use write tools. Those are hidden from their tool list and rejected if called by name.
- They cannot use the credential anywhere else, because they never have it. Whether they can reach the server by other means depends on your network.
- Every call is recorded under their name, and revoking their key stops the next request.

Reeve has no per-record rules, so a permitted order tool returns any order in the store.

### Why client tokens are not forwarded to upstreams

The gateway never sends a user's API key, session cookie or chat delegation token to an upstream. If it did:

- any upstream could replay that token against the gateway, and act as the user on every other server;
- an upstream would have to trust a token issued for a different service, which makes it a confused deputy;
- a third-party server would receive a credential for Reeve itself.

Each upstream instead receives only the credential an administrator configured for it, and the gateway records who made the call. The MCP authorization specification also forbids passing client tokens through to upstream APIs.

### A registered server is malicious or compromised

Such a server can return tool descriptions written to steer the model, oversized or malformed results, hostile schemas and slow responses. It also sees its own credential and the arguments of calls routed to it. The gateway limits the damage:

- Newly discovered tools are administrator-only until reviewed. A catalog with duplicate names, colliding aliases or a tool name containing its own credential is rejected.
- Descriptions are data, not instructions. Authorization is decided by the gateway, and changes follow your rules, which ask by default.
- Schemas allow only in-document references and are checked in a killable worker with size, depth and time limits. Results are size-limited and validated against the reviewed output schema.
- Deadlines and per-upstream concurrency limits keep other servers working while this one stalls.
- It never receives user keys, sessions or other servers' credentials. URL checks stop it being registered at internal or metadata addresses, and redirects are not followed.
- Disabling or removing it takes effect on the next discovery and call. Activity shows every call it received.

What remains: a user can still approve an unwanted action that their role allows, and the server learns whatever arguments it is sent.

### One team member against another

A member sees only their own keys and Activity. They cannot list or revoke other users' keys, change roles, invite users or manage connections. Each member has their own request limits, but chat shares one provider quota, so one member can use up chat capacity for the team until the cooldown ends.

An administrator can revoke any key, change roles, deactivate accounts and read the team's Activity. They still cannot recover another user's key or password, because Reeve stores only hashes, and a full key is shown only when it is created. The last active administrator cannot be demoted or deactivated.

## Deployment boundaries

Use HTTPS for anything other than your own computer. Reeve then marks its cookies secure and tells browsers to use HTTPS only. Traffic between Compose services is not encrypted.

The bundled store starts with synthetic products and sample policy/shipping rules. Before handling real customers, configure business policies and evaluate what data is sent to the model provider. Treat prompts and tool results as data disclosed to that provider.

Keep Reeve up to date, review newly discovered tools, replace exposed credentials and [back up](operations.md#back-up) the database and secret key. See [Configuration](configuration.md#share-reeve-with-a-team) before exposing an installation.
