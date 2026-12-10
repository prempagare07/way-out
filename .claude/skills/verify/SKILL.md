---
name: verify
description: Run Way Out's lint, format and test checks for the API (api/) and web app (web/), and report what failed. Use before every commit and after any code change.
---

# Verify

Run from the repo root. Run the part that covers what you changed. Run both before a PR.

## API (changes in `api/`, `data/`, `evals/`, `voice/`)

```bash
cd api && uv run ruff check . && uv run ruff format --check . && uv run pytest -q
```

By default the tests use an in-memory mock Mongo. Run them against real MongoDB whenever the change touches requests, assignments, dispatch or the database layer, because only a real database proves atomic accept. Start local Mongo (`docker compose -f infra/docker-compose.local.yml up -d --wait`), then:

```bash
cd api && MONGODB_TEST_URI="mongodb://localhost:27017/?directConnection=true" uv run pytest -q
```

## Web (changes in `web/`)

```bash
cd web && pnpm lint && pnpm typecheck
```

## Rules

- If a check fails, fix the cause and run it again.
- Never skip, weaken or delete a test to get a pass. If a test looks wrong, say why and ask Prem.
- `ruff format --check` failing means run `uv run ruff format .` and re-check. Don't hand-format.
- Report each check as pass or fail, with the first lines of any failure. Don't claim "all green" without the output.
