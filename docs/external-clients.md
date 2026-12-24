# AI clients

Give an MCP client Reeve's address, ending in `/mcp`. The client opens Reeve in your browser, where you sign in and agree. It never sees your password or a store credential.

Changes follow your [rules](approvals.md) in every client, and by default each one waits for a person to approve it. The client says so and can fetch the result later with `reeve_check_approval`.

## Connect by signing in

Replace the address if your installation has its own domain. **Team & keys** (or **My API keys**) shows the right one to copy.

### Claude Code

```sh
claude mcp add --transport http reeve http://localhost:8080/mcp
```

Then run `/mcp` inside Claude Code, choose `reeve` and authenticate.

### Claude on the web and desktop, and ChatGPT

These connect from their company's servers, so Reeve needs a [public HTTPS address](configuration.md#share-reeve-with-a-team). In Claude, add a custom connector with your `/mcp` address. In ChatGPT, add it as an app or connector that uses OAuth; depending on the plan this needs developer mode or an administrator. Leave fields for a client ID or secret empty.

### Cursor

Add this to `.cursor/mcp.json`, then connect it in Cursor's MCP settings:

```json
{
  "mcpServers": {
    "reeve": {"url": "http://localhost:8080/mcp"}
  }
}
```

### VS Code

Add this to `.vscode/mcp.json`. VS Code asks you to sign in when it starts the server:

```json
{
  "servers": {
    "reeve": {"type": "http", "url": "http://localhost:8080/mcp"}
  }
}
```

### What you agree to

The page in Reeve names the app, says where your browser goes next, and shows which account it will use.

- **Confirmed by** a site means that the app's own website vouches for it. **Not confirmed** means that the app only told Reeve a name, which anyone could choose. Some honest apps do that. Continue only if you just started this yourself and know the address it returns to.
- Administrators choose between **Look things up and make changes** and **Only look things up**. With the second, the app does not even see tools that change something.
- An app acts as you, with your current role. It cannot approve changes.

An app stays connected while it is used. After 30 days without use, it has to sign in again. **Disconnect** in **Team & keys** ends its access at once.

## Connect with a key

Use a personal key for scripts, for clients that cannot sign in, and when Reeve has neither HTTPS nor a `localhost` address.

1. Open **My API keys**, or **Team & keys** if you are an administrator.
2. Create a key named after the client and choose how long it should work. Tick **Only look things up** if it should never change anything.
3. Copy the key. Reeve shows it once.

Send it in the `Authorization` header. In Claude Code:

```sh
claude mcp add --transport http reeve http://localhost:8080/mcp --header "Authorization: Bearer YOUR_KEY"
```

In `.cursor/mcp.json` and `.vscode/mcp.json`, add it to the entry above:

```json
"headers": {"Authorization": "Bearer YOUR_KEY"}
```

Keep files that contain a key out of version control.

## Check it

Ask the client to list its Reeve tools, then use one. The call appears in **Activity** under your name. Tool names look like `woo__list_products_1a2b3c4d`: the connection, the tool, and a short code that keeps equal names from different services apart.

After disabling a connection or changing permissions, refresh the catalog or reconnect. Stale tool names are rejected even if a client caches them. Revocation takes effect on the next request, including an initialized transport; a call already dispatched may finish.

## Ask a question with the reference agent

Run the reference agent from a clone of the [repository](https://github.com/satwiksps/reeve), which includes `examples/ask_gateway.py`, a standalone client using the official MCP and Google Gen AI SDKs. It discovers tools over HTTP without importing Reeve's backend. The model can use only those tools, with no shell, filesystem, browser or direct upstream access.

Run `uv sync --frozen` first. It needs a member's Reeve key and your own Gemini key.

Put the two keys in your shell's environment. In Bash or Zsh:

```sh
export GATEWAY_URL=http://localhost:8080/mcp
read -rs GATEWAY_API_KEY && export GATEWAY_API_KEY
read -rs GEMINI_API_KEY && export GEMINI_API_KEY
uv run python examples/ask_gateway.py --prompt "Read today's orders and the shipping policy. Which orders qualify for free shipping? Cite order IDs and the policy version."
```

In PowerShell, set `$env:GATEWAY_URL`, `$env:GATEWAY_API_KEY` and `$env:GEMINI_API_KEY` instead. The prompt needs the [sample store](getting-started.md#try-the-sample-store).

If there are no orders today, an empty result is expected. Use an actual order ID in a follow-up prompt if you want to inspect an older order.

The default model is `gemini-3.1-flash-lite`. To use another compatible model, pass `--model MODEL_NAME`. Quota and availability depend on your account; check [Google's pricing and limits](https://ai.google.dev/gemini-api/docs/pricing). The agent does not automatically switch models or retry provider failures.

### Agent limits

The agent accepts up to 40 read-only tools and 48 KiB of function declarations. It follows MCP pagination and rejects incomplete or malformed catalogs. Larger catalogs fail before a model request; use console chat's [bounded tool discovery](system-design.md#large-tool-catalogs-in-chat) or a client with its own tool-selection strategy.

An agent run has a 120-second deadline, 45 seconds per model request, at most six model rounds and eight tool calls. Only explicitly read-only tools are offered to the model. Requests include `X-Reeve-Read-Only: true`, so the gateway also rejects a tool reclassified as a write during the run, even if the key belongs to an administrator.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| Connection refused | Reeve is running, the address ends in `/mcp`, and a `localhost` address is used on the same computer |
| Unauthorized | The full key is present, belongs to this installation, and is neither revoked nor expired. For an app, disconnect and connect again |
| The client never opens a browser | It supports signing in to MCP servers, and Reeve uses HTTPS or a `localhost` address. Otherwise use a key |
| "This app could not be connected" | Remove Reeve from the client and add it again, because it may be using an old registration. Reeve also has to reach the website the client names, such as `claude.ai`. If your server has no way out to the internet, use a key |
| Claude or ChatGPT cannot reach Reeve | The address is public and has a valid certificate. They cannot reach `localhost` or a private network |
| A tool is missing | Your role permits it and its connection is enabled; refresh the client catalog after changes |
| A cached tool name fails | List tools again and use the complete current name |
| The agent cannot access Gemini | The provider key is set, the configured model is available and the account has quota |
| The agent rejects a large catalog | Use console chat or a client with bounded tool selection |

For automated integration checks, see [External client verification](development.md#external-client-verification). For protocol details, see the [Inspector CLI documentation](https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md) and [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).
