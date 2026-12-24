# Contributing to Reeve

Bug reports, documentation fixes and code are all welcome. For anything larger than a small fix, open an issue first so we can agree on the approach before you spend time on it. The [roadmap](ROADMAP.md) shows what is planned.

## Set up

You need Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 24. uv installs the right Python version for you.

```sh
git clone https://github.com/satwiksps/harbor.git reeve
cd reeve
uv sync
npm ci --prefix dashboard
```

## Check your change

```sh
uv run ruff check reeve upstreams tests scripts examples
uv run python -m pytest -q -n auto
npm run build --prefix dashboard
```

These run without Docker or a cluster. Tests that need PostgreSQL are skipped unless `TEST_POSTGRES_URL` is set; CI runs them. The [development guide](docs/development.md) covers the browser suites, the live checks and the documentation build.

## Make the change

- Add or update a test with every behavior change. A bug fix should include a test that fails without it.
- Update the guides in `docs/` when you change something a user or operator can see.
- Database changes need an Alembic migration in `reeve/migrations/versions`.
- Never commit credentials, customer data or `.secrets/`.

## Commits and pull requests

Keep each commit to one change and start the subject with its type:

```
fix: retry the first database connection during startup
feat: add optional expiry to personal keys
docs: explain how approvals reach external clients
```

Types in use are `feat`, `fix`, `docs`, `test`, `refactor`, `ci`, `build` and `chore`. In the pull request, explain what changes for the user, how you tested it and which issue it closes. Small pull requests get reviewed faster.

## License

Contributions are accepted under the [Apache License 2.0](LICENSE). Content under `docs/` uses the [MIT license](docs/LICENSE).
