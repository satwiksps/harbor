# Using the console

Sign in with the account created during [installation](getting-started.md#start-reeve), or accept an invitation from an administrator. Reeve does not have public self-registration.

| Page | What it is for |
| --- | --- |
| **Overview** | What waits for you, what AI clients did lately, and whether your stores answer |
| **Approvals** | Decide about changes that wait for a person, or follow your own requests |
| **Activity** | Every call: who made it, through which client, and how it went |
| **Assistant** | Ask about the store without leaving the console |
| **Stores** | Your stores and MCP servers, and who may use their tools |
| **AI clients** | Connect Claude, ChatGPT and others, and create keys |
| **Rules** | What may happen without asking. Administrators change them |
| **People** | Invite people and manage roles. Only for administrators |
| **Settings** | Your password, the theme and, for administrators, alerts |

The first four are at the bottom of the screen on a phone, and **More** has the rest. The console follows the light or dark theme of your device. Choose another one in **Settings** or in the account menu, where you also sign out. Reeve and WordPress use separate accounts.

A new installation shows its next steps on the Overview: connect a store, connect an AI client, decide what may happen without you, and invite your team. Once calls come in, their numbers take over. Days start at midnight where you are.

## Roles and permissions

The bundled connections start with these permissions:

| Action | Administrator | Member |
| --- | --- | --- |
| Look up products, stock, orders, sales, policies and shipping estimates | Yes | Yes, for tools open to the team |
| See customers' names, contact details and addresses | Yes | No |
| Change products, stock, orders and coupons, or refund | Yes, under your [rules](approvals.md) | Only with tools you open to the team, under the same rules |
| Approve changes and edit rules | Yes | No |
| See stores and their state | Yes | Yes |
| Connect, edit or pause stores and MCP servers | Yes | No |
| Change tool permissions or manage the team | Yes | No |
| Create and revoke API keys | Own keys or another member's keys | Own keys |
| Connect AI clients by signing in | For themselves | For themselves |
| Disconnect AI clients | Anyone's | Their own |
| View activity | All users | Own activity |

These rules are enforced by the backend. Newly discovered tools default to administrator-only until an administrator reviews them and marks them as read tools. A read permission means the tool is made available to members; only assign it to a tool whose behavior you trust to be read-only. For a store's own tools Reeve knows which ones make changes, and says so next to each one.

[Rules and approvals](approvals.md) apply on top of these permissions, to the assistant and to every other AI client.

## Use the assistant

The assistant uses the tools that are open to you. Start with a question, such as:

> What products are in the store?

The suggestions put a question in the message box, so you can edit it before sending. Answers can have headings, lists, tables and code. Images appear as links. If you scroll back while an answer arrives, your place is kept; **Jump to latest** takes you to the end.

What each tool was sent and what it answered stays visible in the conversation. You can also ask for a change:

> Publish a product called Field notebook priced at INR 249, SKU FIELD-NOTEBOOK-01.

Unless a [rule](approvals.md) allows it, the change is shown with its values before and after. Administrators approve it right there. A member's request waits in **Approvals** for an administrator, and the conversation can go on meanwhile. New products stay drafts unless you ask to publish them. Choose a SKU that is not already in the store.

If a change times out, check the store before trying again. A lost answer does not prove that the store refused the change, and Reeve does not repeat changes by itself.

The conversation is kept in this browser tab. Reloading, signing out or starting a new chat clears it; opening another page does not. The calls it made stay in Activity. Only a limited part of a long conversation is sent to Gemini, so repeat an older detail if the next request needs it.

### Provider rate limits

If Gemini returns a quota error, the assistant keeps your message available to retry and shows a countdown before you can send it again. It does not resend automatically. Reeve pauses new model requests for everyone using the same copy of Reeve during this cooldown. It uses the provider's retry hint when available, otherwise 60 seconds. A cooldown ending does not guarantee that daily quota has reset. Connections, Activity and [direct MCP calls](external-clients.md#connect-by-signing-in) remain available without Gemini.

[Gemini quotas](https://ai.google.dev/gemini-api/docs/rate-limits) apply per project, not per API key. Check the configured project's limits in Google AI Studio. Extra keys do not increase that project's allowance. To use less quota, ask focused questions, request smaller result pages, and start a new chat when earlier context is no longer needed. Reeve does not switch accounts or enable billing automatically.

Chat accepts three simultaneous requests per gateway process. If all slots are occupied, it asks you to retry shortly instead of leaving another request waiting. Writes are never automatically repeated after a provider or connection failure.

If the AI response times out after a tool returns data, chat keeps those tool results and marks the answer as incomplete. Open the result to inspect the retrieved data. If no tool has returned yet, chat shows a timeout error instead.

## Use the sample store

1. Open the storefront from the console's **Open store** link. Browse the catalog or a product page and choose **Add to cart**.
2. Open the cart to review quantities, remove products and see the shipping estimate.
3. Proceed to checkout with fictional customer details and an Indian address, such as Bengaluru, Karnataka, 560038.
4. Choose **Cash on delivery** and place the order. No money is collected and no shipment is booked.
5. Return to console chat and ask: `What orders came in today?` If you have a WordPress administrator account, you can also inspect the order under **WooCommerce > Orders**.

The store uses INR and the Asia/Kolkata timezone. It has no outbound email provider. Products created through an approved chat request become available in this same store.

## Invite a member

In **People**, choose **Invite someone** and copy the link. Invitations are delivered by copying the link; the application does not send email. They expire after two days and can be accepted once.

Accepting an invitation signs in as that invited account, replacing any existing session in the same browser profile. Other tabs refresh their identity and clear the previous account's workspace state. Use a separate browser profile if you need administrator and member sessions open simultaneously.

An invalid, expired or used link leaves the current session unchanged. An existing member can sign in through `/login`. Keep invitation links private because their tokens allow account creation. The invited person chooses a display name and a password of at least 12 characters.

## Connect an AI client

**AI clients** shows the address to enter in Claude, ChatGPT, VS Code or another MCP client. The client opens Reeve, where you sign in and agree; [AI clients](external-clients.md) explains the page and lists the steps for each client. Every app you connect appears in the list with its last use. Select **Disconnect** to end its access at once.

## Create an API key

Scripts and clients that cannot sign in use a key. Open **AI clients** and select **Create key**, give it a recognizable name, choose when it expires and copy the full key when it appears. The complete key is shown only once. Administrators can also issue a key for another active user; that key uses the selected user's permissions.

Keys last 90 days unless you choose otherwise. The list marks a key **Expires soon** in its last week and **Expired** after that. An expired key cannot be extended: create a new one and replace it in the client. Choose **Never** only for something that has to run unattended.

Tick **Only look things up** for a key that should never change anything. It hides those tools from the client, even if the key belongs to an administrator.

The client needs the gateway's `/mcp` URL and the key as a bearer credential. It does not receive store or upstream credentials. Keep the key private, and revoke it when the client no longer needs access.

Follow the [external client guide](external-clients.md) for MCP Inspector and the standalone reference agent. A question that uses two connections is:

> Read the shipping policy and quote delivery for an INR 1700 order to Karnataka, India. Use both tools.

This combines the Store policies and Shipping connections. Shipping quotes use the sample store's rate table, not a carrier integration. Ask for the shipping policy to see the current rules and free-shipping threshold.

## Manage connections and access

Administrators manage connections and who can use each tool in **Stores**. For a store, follow [WooCommerce stores](woocommerce.md). For an MCP server:

1. Choose **Add MCP server** and enter a name, a unique slug, its MCP URL and the authentication it requires. A slug is a short identifier such as `inventory`. Public destinations must use HTTPS; internal destinations must be approved in deployment configuration.
2. Check the connection and expand its tools. The slug becomes part of each external tool name and cannot be changed later.
3. Review each tool before granting **Read access**. **Write access** keeps it restricted to administrators, and your rules apply. Mark tools that only look things up as **Read access**, or every call to them asks for approval.
4. Save permission changes, then refresh the external client's catalog if it is already connected.

Use the tool search inside a connection to find a tool by name or description. Filtering does not discard unsaved permission changes, including changes to rows hidden by the current search. The change count and **Save permissions** button show when a save is still needed.

Connection status refreshes while the page is visible. Disabling a connection removes its tools from discovery; removing it also deletes the registration. Both preserve past activity. Stale direct calls are rejected even if a client retains a cached tool name. A blank credential field during editing preserves the existing credential; use the explicit removal option to clear it.

Revoke a key or disconnect an app in **AI clients** when it is no longer needed. Its next request fails, including requests on an initialized MCP transport. An operation that has already been dispatched may still finish. The system also prevents demoting or deactivating the last active administrator.

Lists show what is active. Use **Show deactivated**, **Show revoked** or **Show earlier ones** for the rest, for example to let someone back in.

Change your own password in **Settings**. Every other browser is signed out. Keys and connected apps keep working, so end them too if someone else may have used your account.

## Read activity and recover from errors

**Activity** lists every call with its time, the person, the AI client and the outcome. Changes are described in words, such as "Refund 210.00 INR on order 1039". Members see their own calls; administrators see everyone's. Filter by store, person, outcome, or only changes. **Details** shows the rule that applied, who approved it, the exact tool, the error and the request ID.

**Speed and failures** counts the last hour, day or week. **Usual time** is the median: half of the calls were faster. **Slow calls** is the 95th percentile: 19 of 20 were faster. Both cover the whole call, including Reeve and the connection. Calls that were blocked, cancelled or are waiting count as calls, but not as failures. **No data** means that nothing ran, and a few calls are not enough to judge by. For exact definitions, see the [API reference](CONTRACT.md#activity).

| What you see | What to do |
| --- | --- |
| The assistant is off | Ask the operator to configure the provider key; connections and external MCP remain available |
| Provider quota error | Wait for the provider's quota to become available; external MCP tools do not need Gemini |
| A call timed out | Check the store and Activity before repeating a write; for a large read, request fewer records |
| A store is not reachable | Inspect its error and check the service; other connections can still work |
| "These numbers are unavailable" in Activity | Use **Try again**. The list of calls can still work |
| A request expired, or the values changed | Ask for the change again, or review the new values |
| Key was revoked or expired, or the session ended | Create a new key, or sign in again |

For service and deployment failures, use [Troubleshooting](operations.md#troubleshooting). For permission boundaries, read [Security](threat-model.md).
