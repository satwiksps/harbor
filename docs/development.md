# Development and testing

You need Python 3.12 through [uv](https://docs.astral.sh/uv/) and Node.js 24. Docker is needed only for the database tests and the live checks. Run commands from the repository root unless a directory is shown.

## Source map

| Directory | Responsibility |
| --- | --- |
| `reeve/` | Gateway, sessions, permissions, connections, chat and migrations |
| `reeve/stores/` | Built-in store connections and their tools |
| `dashboard/` | React and TypeScript console |
| `upstreams/` | Sample MCP services: policies and shipping |
| `docker/wordpress/` | Sample store image, theme, product artwork and setup |
| `tests/` | Unit, protocol, browser and live checks |
| `scripts/` | Documentation build and image checks |
| `examples/` | A standalone MCP agent |
| `docs/` | These pages |

Read the [architecture](system-design.md) before changing how the parts work together.

## Install and check

```sh
uv sync
uv run ruff check reeve upstreams tests scripts examples
uv run python -m pytest -q -n auto
npm ci --prefix dashboard
npm run build --prefix dashboard
```

The console build checks types first. [Assets and licenses](brand-notes.md) lists the bundled fonts and icons.

Tests that need real row locks are skipped unless `TEST_POSTGRES_URL` points at a disposable PostgreSQL database. CI always runs them:

```sh
docker run -d --rm --name reeve-test-db -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -p 127.0.0.1:55432:5432 postgres:17.11
export TEST_POSTGRES_URL=postgresql+psycopg://test:test@127.0.0.1:55432/test
```

Never point it at real data. Memory limits on schema validation are checked on Linux only.

## Run Reeve from source

Start only the database, then Reeve, then the console with live reload:

```sh
docker run -d --rm --name reeve-dev-db -e POSTGRES_USER=reeve -e POSTGRES_PASSWORD=reeve -p 127.0.0.1:5432:5432 postgres:17.11
export DATABASE_URL=postgresql://reeve:reeve@127.0.0.1:5432/reeve
export REEVE_DATA_DIR=.runtime/data
uv run python -m reeve
```

```sh
npm run dev --prefix dashboard
```

Open [localhost:5173](http://localhost:5173) and enter the setup code from the log. Vite serves the console there and passes API calls to port 8080. Set `VITE_PROXY_TARGET` to use another installation.

## Browser checks without live mutations

To match CI, build the dashboard first, then start a preview from the repository root.

```powershell
npm --prefix dashboard run preview -- --port 5175 --strictPort
```

If a browser check fails in CI, the Checks annotation names the failing suite or preview. Download `browser-check-evidence` within seven days for the preview log, suite output and any reports or screenshots written before the failure.

Run the harnesses in another terminal. To check a deployed dashboard, replace the preview URL with its address. The harnesses intercept API responses in the browser and do not send application mutations or provider requests.

```powershell
uv run playwright install chromium
$env:REEVE_URL = 'http://127.0.0.1:5175'
uv run python -m tests.browser_accessibility
uv run python -m tests.browser_observability
uv run python -m tests.browser_console
uv run python -m tests.browser_auth_resilience
uv run python -m tests.browser_chat_resilience
uv run python -m tests.browser_management_resilience
uv run python -m tests.browser_activity_resilience
uv run python -m tests.browser_stores
uv run python -m tests.browser_approvals
uv run python -m tests.browser_connect
uv run python -m tests.browser_overview
uv run python -m tests.browser_pages
Remove-Item Env:REEVE_URL
```

They cover keyboard access, responsive layouts, Activity metrics and filters, formatted replies, unsafe Markdown, reading position, approval focus, agreeing to connect an app, unsaved permission edits and member controls. The resilience checks exercise expired sessions, account changes during pending requests, provider cooldowns, malformed replies, uncertain mutations and concurrent connection edits. `tests.browser_pages` opens every page in both themes and three sizes, and checks each view with [axe-core](https://github.com/dequelabs/axe-core) for contrast, names and structure. Add new pages and dialogs to its list. CI runs all twelve harnesses against a production frontend build. Browser fixtures cannot establish that a deployed backend or provider works.

The pictures in the README show the made-up shop from `tests/console_sample.py`. After a visible change, take them again with the preview running:

```sh
REEVE_URL=http://127.0.0.1:5175 uv run python scripts/take-screenshots.py
```

### Changing how the console looks

Every colour is a pair for light and dark in `dashboard/src/styles/tokens.css`. Use those names and write no colour anywhere else, and both themes stay complete. `parts.css` has the buttons, forms, lists and dialogs that pages share; look there before adding a class.

Three habits keep it readable:

- Amber means that something waits for a person. Nothing else is amber.
- A state has an icon and a word, never only a colour.
- A changed value is shown before and after, with figures lined up.

## Checks against a running installation

These use the real API, browser and sample store. They create accounts, change connections and place test orders, so run them only on an installation you can throw away.

Start one from nothing, set it up, then run any of the suites:

```sh
docker compose -f compose.yaml -f compose.sample-store.yaml up -d --build
uv run playwright install chromium
uv run python -m tests.install_journey --sample-store
uv run python -m tests.acceptance
uv run python -m tests.live_store
uv run python -m tests.live_approvals
uv run python -m tests.live_connect
uv run python -m tests.browser_ui
uv run python -m tests.browser_invitation
uv run python -m tests.browser_visual
```

`tests.install_journey` follows the installation guide: it reads the setup link from the log, creates the administrator in a browser, connects an MCP client, restarts Reeve and checks that everything survived. The other suites sign in with the public sample account in `tests/sample_store.json`.

Acceptance covers the sample store and both MCP servers, hidden write tools, disabled connections, SSRF protection, revoked keys and audit isolation. UI regressions combine real sign-in with browser fixtures for failure and race conditions. `tests.live_store` uses every built-in store tool through a real MCP connection and compares the results with WooCommerce itself. `tests.live_approvals` lets one client ask and a separate session decide, including three approvals at the same moment. `tests.live_connect` connects an MCP client that knows only the address, with a browser playing the person, then renews and ends its access. The invitation check accepts real invitations and changes its browser session. Visual checks inspect widths from 320 to 1440 px. Reports and screenshots stay under `.runtime`; temporary API keys are revoked during cleanup.

### Storefront

The storefront harness needs the starter bottle and notebook products to be published:

```powershell
uv run python -m tests.browser_store
```

It checks keyboard add-to-cart, cart counts, quantity changes, remove and undo, empty carts, checkout validation and shipping totals in isolated shopping sessions. It needs no administrator login or Gemini key. By default it places no orders and empties its carts before closing.

Add `--checkout` only on a test deployment to place a synthetic cash-on-delivery order and check the receipt. An uncertain checkout is recorded and never automatically resubmitted; inspect the store before rerunning it. The resulting order remains in the store.

### Live chat and checkout

These checks use the configured Gemini key and consume provider quota. The browser acceptance flow also submits a test checkout:

```powershell
uv run python -m tests.acceptance --chat
uv run python -m tests.browser_acceptance
```

`tests.browser_acceptance --audit-only` checks only Activity. It does not verify checkout or chat.

### Five complete order journeys

`tests.live_order_journey` places five synthetic cash-on-delivery orders, then retrieves each through administrator and member chat and MCP Inspector. It checks order amounts, quantities, shipping, write approvals and cancellation, hidden member write tools, direct-call denial, and Activity attribution. It also exercises desktop and narrow layouts.

Install the [pinned MCP Inspector](#external-client-verification) first. The selected deployment needs an active member's `demo-member.json` beside `development.json`, as created by `tests.acceptance`, and these published starter products: `REEVE-NOTEBOOK-01`, `REEVE-BOTTLE-01` and `REEVE-TOTE-01`. Keep their standard prices and 0.5 kg weight. For a hosted test installation, set the [deployment URLs, credentials and evidence directory](#testing-a-public-deployment) before running:

```powershell
uv run python -m tests.live_order_journey
```

This uses the deployment's configured Gemini key, consumes provider quota and honors `Retry-After` within a bounded retry budget. It cancels its own test orders and revokes its temporary keys; inspect the private report for cleanup failures. Cancelled orders remain in the store's history.

To continue an interrupted run, pass the report path printed by the command:

```powershell
uv run python -m tests.live_order_journey --resume '.runtime/order-journey/<run>/report.json'
```

Resume reuses a recorded successful checkout without placing that order again. It refuses to resubmit an uncertain checkout. Reconcile that attempt in the store before continuing; do not start another run to bypass the guard.

### Testing a public deployment

Set both application URLs and use that deployment's credentials. Write a `credentials.json` with `admin_email` and `admin_password` in a private folder that Git ignores.

```powershell
$env:REEVE_URL = 'https://console.example.com'
$env:REEVE_STORE_URL = 'https://store.example.com'
$env:REEVE_TEST_CREDENTIALS = (Resolve-Path '.secrets/staging/credentials.json').Path
$env:REEVE_TEST_OUTPUT_DIR = Join-Path (Get-Location) ('.runtime/staging-' + (Get-Date -Format yyyyMMdd-HHmmss))
uv run python -m tests.acceptance
uv run python -m tests.browser_invitation
uv run python -m tests.browser_visual
```

Replace the example hosts with the intended test deployment. Run suites sequentially, use synthetic data and inspect cleanup results. Failed reports are useful for diagnosis; retain them alongside successful reruns.

Clear the four variables when returning to local testing:

```powershell
Remove-Item Env:REEVE_URL, Env:REEVE_STORE_URL, Env:REEVE_TEST_CREDENTIALS, Env:REEVE_TEST_OUTPUT_DIR
```

## External client verification

For ordinary client configuration, use [external MCP clients](external-clients.md). To test the integration harness, first install its pinned Inspector in the ignored tools directory:

```powershell
npm.cmd install --prefix .tools/external-client --no-audit --no-fund @modelcontextprotocol/inspector@2.11.0
uv run python -m tests.external_agent --prepare-only
uv run python -m tests.acceptance
uv run python -m tests.external_agent --inspector-only
```

`--prepare-only` checks the installed Inspector without API calls. Acceptance creates a test member and saves its credentials in `.secrets/demo-member.json`, or alongside the selected deployment credentials. `--inspector-only` checks tool discovery and an order read without calling a model. Run these against an idle test installation.

For the natural-language workflow, save a Gemini key as `gemini-api-key.txt` beside the credentials file, which is `.secrets/sample-store/` by default. Then run:

```powershell
uv run python -m tests.external_agent
```

This launches `examples/ask_gateway.py`, requires successful calls to at least two upstreams under the member's identity, and revokes the temporary key afterward. Add `--order-id ID` to include a specific existing order in the shipping check. The report is saved privately under `.runtime`; an answer that merely claims to have called tools does not pass.

## Documentation

MkDocs builds a static site from `docs/`. Install its locked dependencies in a separate environment, then preview on loopback:

```powershell
uv venv .runtime/docs-venv --python 3.12
uv pip sync docs/requirements.txt --require-hashes --python .runtime/docs-venv/Scripts/python.exe
.runtime/docs-venv/Scripts/python.exe -m mkdocs serve --dev-addr 127.0.0.1:8765
```

Open `http://127.0.0.1:8765`. On Linux or macOS, use `.runtime/docs-venv/bin/python`. For publication, run the strict build:

```powershell
.runtime/docs-venv/Scripts/python.exe scripts/build-docs.py
```

The helper validates approved inputs, relative links, heading anchors and publication exclusions. New pages need entries in `mkdocs.yml` and `PUBLIC_DOCS` in `scripts/build-docs.py`. Use relative `.md` links and check changed pages on both desktop and narrow screens. Files under `docs/` can become public even when absent from navigation, so review assets as carefully as prose.

Publish only `.runtime/docs-site`, never the repository root, `.runtime` or the raw source directory. `DOCS_SITE_URL` sets canonical links and should match the public documentation address.

## Continuous integration

Every push runs:

- the Python tests, including the PostgreSQL cases, and the seven browser suites with fixtures
- a clean Compose installation with the sample store, set up through a real browser, followed by the acceptance suite
- the same installation with two copies behind the proxy, which are stopped and killed while a client works
- a check that password hashing stays inside its memory budget in the built image
- the documentation build
- CodeQL for the Python, TypeScript and workflow code

CI never calls a model provider. Run the live chat checks yourself after changing `reeve/chat.py`.
