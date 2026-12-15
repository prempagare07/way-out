# From hackathon prototype to product

What to remove, what to switch off in prod, and what to build, in the order to do it. Each phase is a separate branch and PR. Run `verify` before every commit.

The dispatch core stays as it is:

- the ride state machine (`api/requests.py`);
- dispatch and the Hungarian matcher (`api/dispatch/`);
- the honesty guard and templates (`api/agent/honesty.py`, `templates.py`);
- the dialer, callbacks and live updates (`/live`);
- the console, driver and calls screens.

## Phase 0: close the open endpoints (do this first)

**Status: done** on `feat/auth-roles` (December 2026), with the sim gate from `chore/gate-sim`. Every route now has a row in `api/core/access.py` (CONTRACT §2 Access) and a route with no row is refused. The table and steps below are kept as the record; the ticks say how each step was closed.

Before that, nothing below required a login. On a public URL, anyone could:

| Endpoint | What a stranger can do |
|---|---|
| `POST /sim/seed`, `/sim/census`, `/sim/control`, `/sim/drive-test` | wipe and replace the whole world |
| `POST /calls/dial` | place real phone calls (they cost money and reach real people) |
| `GET /calls`, `GET /calls/{id}` | read call transcripts and household details |
| `POST /assignments/{id}/approve`, `accept`, `decline`, `cancel`, `progress` | approve, cancel or fake rides |
| `POST /vehicles/{id}/position`, `presence`, `safety`, `POST /vehicles/volunteer` | move vehicles, add fake drivers |
| `POST /plans/solve`, `POST /roads/closures`, `POST /zones/{id}/drill*` | change plans, roads and zones |
| `POST /calls/kiosk` | public on purpose, but no rate limit |

Steps:

1. ✅ **Lock down quickly.**
   - ✅ Don't register the `sim` router when `ENV=prod` (`chore/gate-sim`).
   - ✅ `/calls/dial`: operators and admins only (the access table), rather than the internal token.
   - ✅ Refuse to start in prod when `INTERNAL_TOKEN` is the default `dev-token-change-me` or `CORS_ORIGINS` is `*` (also when a `WORKOS_*` setting is missing).
2. ✅ **Add login with roles:** WorkOS AuthKit, with `admin`, `operator`, `driver`, `resident` (ARCHITECTURE §6.7). The original ask:
   - Operators: console, calls, approvals, plans, roads, zones.
   - Drivers: only their own vehicle and assignments.
   - Residents: only their own household.
   - Pick a provider with a free tier, or a simple email magic link plus JWT signed by the API. Add the contract changes to `docs/CONTRACT.md`.
3. ✅ **Rate-limit the public endpoints.** `/calls/kiosk` and `/vehicles/volunteer` are gone; sign-up is rate-limited by WorkOS, and the signed-in writes per user (`POST /me/join`, `PUT /me/household`, `POST /me/driver-application`; CONTRACT §2).
4. ✅ **Tests:** every protected route returns 401 without a token and 403 with the wrong role (`api/tests/test_access.py::test_access_matrix`), plus a real sign-in per role against WorkOS Staging (`web/e2e/roles.spec.ts`).

## Phase 1: remove what only existed for the hackathon

**Status: done** on `chore/remove-hackathon` (December 2026), plus the `/try` kiosk (`POST /calls/kiosk`, `web/app/try/`) and Gemini. Two differences from this table: fire detections are recomputed from the fire run rather than stored in Mongo (they're deterministic per run), and `docs/simulation.md` was rewritten to explain the simulation rather than dropped. The rows below are kept as the record.

| Remove | Why it existed | Replace with |
|---|---|---|
| `web/app/results/` | the judges' results page | nothing (an internal ops dashboard later) |
| `web/app/landing/TechMarquee.tsx` and its use in `web/app/page.tsx` | the sponsor "Built with" strip | nothing |
| `web/app/system/` + `GET /system/metrics` pitch numbers | sim and eval numbers for judges | real ops metrics later (calls, pickups, response times) |
| `web/app/drill/`, `api/agent/zonewatch.py`, `/zones/{id}/drill*`, `/zones/county-check`, `TINYFISH_*`, `COUNTY_PAGE_URL`, `PUBLIC_WEB_URL` (only zonewatch uses it) | a fake county page for TinyFish to read (a sponsor prize) | a real alert feed that calls `POST /zones/{id}/status` (keep that endpoint) |
| `web/app/report/` | an empty "coming soon" page | build it later, or leave it out |
| `api/hazard/tiger.py`, `TIGER_*`, the Tiger tests | a second database for a sponsor prize | store fire detections in Mongo (a time-series collection) |
| `api/sim/compare.py`, `data/sim-results.json`, `docs/simulation.md` impact claims | pitch numbers | keep the engine for testing (Phase 2); drop the claims |
| `FIRMS_MAP_KEY` | never wired in | add back only when a real FIRMS client exists |
| `CLAUDE_PROVIDER`, `BEDROCK_*`, `AWS_*`, `ALLOW_PAID_MODELS` | multiple model routes for prizes and a "no paid models" team rule | one route: Claude Haiku 5.5, then rules. Rename `claude_fallback_model` to `claude_model`. Keep Gemini only if you want a free backup. |
| The VM setup: `infra/docker-compose.yml`, `infra/Caddyfile`, `infra/bootstrap-vm.sh`, `infra/deploy.sh`, `.github/workflows/deploy.yml`, `.github/workflows/vm-mongo.yml` | the Vultr server, three environments and an Atlas free-tier workaround | `render.yaml`: one Render web service (API with the voice agent mounted at `/voice`) that auto-deploys on push to `main`. Keep `infra/docker-compose.local.yml` for local Mongo. See docs/MIGRATION.md §2. |
| `scripts/github-setup.sh`, `scripts/release.sh`, `.github/pull_request_template.md`, team sections of `CONTRIBUTING.md` and `AGENTS.md` | the four-person workflow | the solo rules in `CLAUDE.md` |
| Old account defaults (`yash-charde` image, old Cartesia agent ID and number, `way-out.vercel.app`) | the old accounts | config values (see docs/MIGRATION.md §5) |

**Hackathon copy to rewrite:**

- `web/app/landing/Site.tsx:61`: "hackathon prototype". Keep an honest "not an official emergency service" line until a county partners.
- `web/app/landing/Site.tsx:97` and `web/app/about/page.tsx:86`: "Built in 24 hours at SunHacks 9.0…".
- `web/app/page.tsx:77`: the tech list; `web/app/page.tsx:211`: "…and judges".
- The landing figures "98%" (`web/app/page.tsx:182`, `web/app/landing/Hero.tsx:100`). These are simulation results; don't market them as product results.
- `api/core/config.py` "The team said no paid models"; `infra/README.md:75` "MongoDB prize".

## Phase 2: keep for testing, switch off in prod

**Status: done** on `chore/gate-sim`: no sim routes in prod, and the web app hides the sim controls when `/health` says `prod`. `/try` went in Phase 1. Prod also never acts on stored stand-ins, and operators get the prod off switch for real calls and fire-set zones (`/ops/control`, `feat/auth-roles`).

These are your test harness. The 99% mobility test and the honesty evals both run on them, and later they can become a drill/training mode for counties. Keep them, but don't load them when `ENV=prod`.

- `api/sim/*` (seed, metro, world, drivers, evacuation replay) and `api/routes/sim.py`.
- Stand-in callers (`api/agent/standin.py`) and `scripts/drive_test.py`.
- `evals/` and `data/personas.json`. Keep the Claude judge, run by hand only.
- `web/app/try/` and the 2.5 km check in `place_visitor`: a dev-only demo until resident sign-up exists.
- `data/scenario*.json`: fake shelters and zones, labeled simulated. Never shown in prod.
- `reach_ladder_scale`, `standin_*` settings: dev only.

How:

- Register the sim routes and the `/try` page only when `ENV != prod`.
- Have the web app hide sim controls when `GET /health` reports `env: prod`.
- Keep the "simulated" badge rule from AGENTS.md.

## Phase 3: production basics

- **Errors:** Sentry SDK in the API (FastAPI) and the web app (Next.js), with DSNs from env.
- **Uptime:** an UptimeRobot monitor on `/health` (see MIGRATION).
- **Always on:** move the Render service from Free to Starter ($7/mo) before real residents depend on it. A sleeping service drops `/live`, stops the background workers, and misses calls.
- **Backups:** Atlas free-cluster backups on, plus test a restore once.
- **Logs:** structured JSON logs with no phone numbers or addresses (the kiosk already avoids logging them; keep that rule everywhere).
- **Config:** fail fast in prod on missing or default secrets.
- **CI:** run the API tests against a real MongoDB (`MONGODB_TEST_URI`), web lint/typecheck, and a Docker build on every PR.

## Phase 4: make it real

1. ✅ **Resident sign-up and consent:** replaces `/try`. Address, phone, mobility needs, and explicit consent to automated calls and texts (`/me`, `feat/auth-roles`; consent is stamped with time and wording version). Nothing sends texts yet.
2. **Real road routing** (for example OSRM or Valhalla, or a hosted routing API with a free tier) instead of straight and L-shaped lines.
3. **Real data feeds:**
   - county evacuation zone status (drives `POST /zones/{id}/status`);
   - shelters;
   - road closures;
   - fire perimeters and detections. NASA FIRMS gets a real client here.
4. **Driver onboarding:** verified volunteers and agency vehicles. *Started:* volunteers apply at `/me/drive` and an operator approves them (`/console/drivers`), which makes them `driver` with their own vehicle. Identity checks and agency vehicles are still to do.
5. **Legal:**
   - consent rules for automated calls (check before calling real people);
   - privacy policy and terms;
   - data retention for call transcripts.

## Order for Claude Code

One phase per branch: `fix/lock-down-endpoints` → `feat/auth-roles` → `chore/remove-hackathon` → `chore/gate-sim` → `chore/prod-basics` → features. Ask before each push and merge.
