# Phase 1 report: hackathon code removed, no simulator in prod

Dec 10, 2026. Plan: [phase-1.md](phase-1.md). Ledger: `.superpowers/sdd/phase-1/progress.md`.

## What changed

**PR #1, `chore/remove-hackathon` (squash `59f4167`)**
- **Pages removed:** `/results`, `/system`, `/report`, `/drill` and `/try` (all now 404), plus the TechMarquee, the "Built with" list and ShareQR.
- **API removed:**
  - `GET /system/metrics`, the drill and county-check routes, and `POST /calls/kiosk`. The kiosk let anyone redirect a real household's calls to their own phone (AUDIT S3, now closed).
  - The zonewatch worker, sim compare, and the two hackathon results files.
- **Gone:**
  - Tiger Data (TimescaleDB). Fire replays are recomputed from the model.
  - The Gemini and Bedrock routes, `CLAUDE_PROVIDER`, `ALLOW_PAID_MODELS` and `FIRMS_MAP_KEY`.
  - Live calls now have one route: Claude Haiku 5.5, with the free rules as fallback. A simulated household never calls Claude.
- **Team workflow removed:** `github-setup.sh`, `release.sh` and the PR template.
- **Copy:**
  - The hackathon lines are gone.
  - The 98% and 99% figures are labeled simulated and link to `/about#data`.
  - The footer says Way Out is not an official emergency service.
- **Contract:**
  - The removed routes are listed as removed.
  - `zones.source: tinyfish` became `webhook`.
  - `fire_run` no longer writes `store` or `detections`.
  - The model setting is now `CLAUDE_MODEL`; the old `CLAUDE_FALLBACK_MODEL` still works.

**PR #3, `chore/gate-sim` (squash `8f795b3`)**
- `/sim/*` is registered only when `ENV` is not `prod`.
- Prod ignores the stored stand-in flags `voice`, `drivers` and `approval`.
- The web app reads `env` from `/health`. In prod it hides the sim controls and never calls `/sim`, and it retries if `/health` fails.
- The Playwright spec runs in CI.
- `smoke.py --flow` skips the seed on prod.

## Test results (on `main` at `8f795b3`)

```
$ uv run --project api pytest api -o addopts="" -q | tail -1
654 passed in 14.60s

$ uv run --project api pytest api -o addopts="" -q -k evacuation | tail -1
3 passed, 651 deselected in 9.21s          # includes mobilityOutBeforeFire >= 0.97

$ scripts/verify.sh api --real-db        (on chore/gate-sim, before merge)
PASS  api ruff check         0s
PASS  api ruff format        0s
PASS  api pytest (real db) 154s

$ scripts/verify.sh all                   (on chore/gate-sim, before merge)
PASS  api ruff check / api ruff format / api pytest / web lint / web typecheck

$ cd web && pnpm test:e2e
  ✓ prod: the console shows no simulator controls and never calls /sim
  ✓ dev: the console keeps the simulator controls
  ✓ prod: the landing page never calls /sim
  ✓ dev: a failed /health is asked again, so the sim controls still appear
  4 passed (23.6s)

$ uv run --project api python evals/run.py          (free rule interpreter; results.json unchanged)
[script ] fields 0.274  roles 0.625  corrections 0/2  honesty 620/620  p50 0.5 ms  p95 0.9 ms
[answers] fields 1.0  roles 0.975  corrections 2/2  honesty 388/388  p50 0.5 ms  p95 0.8 ms
```

CI on `main`: green for both merges (`ci` workflow, api and web jobs).

## Screenshots (390 px and 1440 px; `.playwright-mcp/`, gitignored)

| Screen | Files |
|---|---|
| Landing, prod (after the copy fix) | `home-prod-390.png`, `home-prod-1440.png` |
| About, prod | `about-prod-390.png`, `about-prod-1440.png` |
| Console, dev and prod | `console-dev-390.png`, `console-dev-1440.png`, `console-prod-390.png`, `console-prod-1440.png` |

There is no horizontal overflow on `/` or `/about` at either width. The console overlaps itself at 390 px in both dev and prod. That predates Phase 1 (the console is a laptop screen) and is left for Phase 5.

## What Prem must set up or check

1. **Before the next prod deploy:** look at `simControl` (`_id: "sim"`) in `wayout_prod`.
   - A stored `realCalls: false` left by a drive test keeps real calls off silently, and prod has no route to change it.
   - Prod already ignores the other stand-in flags.
2. **Node.js:** upgrade the local install to 22.23.4 or later (CVE-2026-111497, from the hook warning).
3. **GitHub Actions:** CI warns that `actions/checkout@v4` and `astral-sh/setup-uv@v6` target Node 20. Bump them when convenient.

## Known and still open

- **Unauthenticated routes:** `POST /vehicles/volunteer`, `POST /calls/dial`, every dashboard and driver write, and `/live`. Phase 2 closes them.
- **No off switch in prod:** prod has no control for real phone calls or for the fire setting zones. Phase 2 adds a role-gated one.
- **Map framing:** the prod console frames Oak Creek Canyon whatever world is stored. This only matters if a Scottsdale world is put in the prod database.
- **Deferred minors from the ledger:**
  - `CLAUDE_TIMEOUT_S` is 4.0 s on the live path; about 2.5 s may suit better.
  - `Hazard.source` still allows `firms`.
  - `evals/run.py` has provider-flag leftovers.
  - `dedupe.check()` has a constant reason.

## Next

Phase 2, accounts, login and roles: [phase-2.md](phase-2.md). It waits for your approval.
