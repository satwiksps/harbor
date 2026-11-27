# Changelog

Notable changes to Reeve. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases will use [semantic versioning](https://semver.org/).

## Unreleased

### Added

- A new console, with a dark theme and a layout for phones. The Overview shows what waits for you and what AI clients did, and Activity describes changes in words.
- Activity records which AI client made each call.
- Change your own password in the settings. It signs out every other browser.
- AI clients connect by signing in. Claude, ChatGPT, VS Code and others need only the address; the person agrees in the browser and can disconnect the app later. Personal keys still work.
- Keys and apps that can only look things up, whatever their owner may do.
- Rules that allow, ask about or block a change by tool, connection, person, amount, percentage and daily total. A rule can be tried on past calls before it is saved.
- Approvals for every AI client. A request shows the values before and after, runs exactly once as reviewed, and can need a second person.
- Alerts about waiting requests by Slack, email or signed webhook.
- Connect WooCommerce stores directly, with an address and an API key. 18 tools cover products, stock, orders, refunds, coupons, customers and sales. Several stores can be connected at once.
- Refunds and stock changes that are safe to repeat after a lost answer, also with several copies of Reeve.
- Labels on tools that make changes or show customer details.
- Install with `docker compose up`. One container serves the console, the API and the MCP endpoint, next to PostgreSQL.
- First-time setup in the browser, protected by a code from the server log.
- An optional sample store, and automatic HTTPS for public installations.
- `python -m reeve.admin reset-password` for lost passwords.
- Changing the secret key without entering every credential again.
- Expiry dates for personal keys. New keys last 90 days unless you choose otherwise.
- Several copies behind the HTTPS proxy, with `REEVE_COPIES`. Limits count across all of them, and an AI client keeps working when one stops.
- Old activity is deleted after 90 days, or as set in `REEVE_ACTIVITY_RETENTION_DAYS`.

### Changed

- "Connections" is now called Stores, "Team & keys" became AI clients and People, and alerts moved to Settings. Old bookmarks still work.
- Every change now asks for approval until a rule or the default allows it. Before, only the built-in chat asked, and an administrator's API key could change a store directly.
- Approvals in chat wait 24 hours instead of five minutes, and any administrator can decide about them.
- The project is now called Reeve. It was developed as Harbor. Environment variables, request headers, the session cookie, key prefix, images and Kubernetes resources use the new name, so an existing Harbor installation cannot be upgraded in place.
- The Python package moved from `backend` to `reeve`.
- The console bundles Hanken Grotesk, and its build no longer downloads a font.
- Connection credentials are encrypted in the database instead of a Kubernetes Secret.
- A tool call may take 30 seconds instead of 15, for stores on shared hosting.
- The assistant uses each store's time zone for "today" instead of India's.
- One setting, `REEVE_PUBLIC_URL`, replaces separate settings for links, cookies and allowed origins.

### Fixed

- The assistant timed out on every question when about twenty tools were connected. It no longer asks Gemini for a fixed amount of thinking.
- Reeve waits for the database instead of exiting during startup.
- Tool calls no longer wait while an administrator edits another connection.
- Opening Reeve at the wrong address explains which one to use.
- Messages about invalid input no longer start with "Value error".

### Removed

- The separate WooCommerce MCP service in `upstreams/`. The sample store uses the built-in connection.
- The Kubernetes chart and server scripts. A chart that works on any cluster is planned for 1.0.
- `X-Commerce-Target` and `X-Commerce-Read-Only` request headers.
- Sample store upgrades from unreleased versions.
