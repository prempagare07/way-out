# Repo audit: security, dead code, duplicates

Audited 2026-12-10 at the tip of `chore/own-accounts` (commit `91126ab`): the imported code plus the Render
migration. Findings are verified against the code; tool false positives are listed with the reason they were
dropped, so they aren't re-raised.

## How it was checked

| Check | Tool | Result |
|---|---|---|
| Security review, whole repo | `security-review` skill: one review pass, each finding re-checked in the code | 3 new findings (S1–S3), 6 already tracked |
| Security review, Claude Security plugin | `claude-security` | **not run**: it needs the Workflow tool, which this session doesn't have (enable "Dynamic workflows" in `/config`, new session) |
| Python static security | `bandit -r api` (tests excluded) | 13 hits, all false positives or accepted (S8) |
| Python dependencies | `pip-audit` on `api/uv.lock` | 3 advisories in `litellm` 1.84.0 (S6) |
| Web dependencies | `pnpm audit` | 9 advisories: 1 critical, 4 high, 4 moderate (S5) |
| Secrets in git history and tree | `gitleaks git` + `gitleaks dir` | no leaks |
| Dead code, Python | `ruff --select F401,F841,ERA` on `api/`; `vulture api voice --min-confidence 80` | ruff clean; vulture: 2 hits, both pytest fixtures (D1) |
| Dead code, web | `knip` | 9 unused exports, 3 unused exported types, 1 dependency note (D2–D3) |
| Duplicates | `jscpd api web --min-lines 8` | 8 clones, 107 lines (0.42%) (P1–P5) |

## Security

### High

**S1. `/voice/ws` lets anyone act as the trusted phone agent.** Added by this branch. Must be fixed before any deploy with `VOICE_MOUNT=true`.
- **Where:** `api/voice_mount.py:52-53`, `voice/main.py:37-51`, `voice/client.py:20`, `api/routes/agent.py:36-54`, `render.yaml` (`VOICE_MOUNT: "true"`).
- **Problem:** the Cartesia SDK's `/chats` and `/ws` routes have no authentication. The agent copies `householdId`, `callId`, `callType` and the caller number from the websocket start message, then calls `/agent/start` and `/agent/turn` with `INTERNAL_TOKEN`. `/agent/start` uses those ids whenever the Cartesia call id doesn't match a call we placed.
- **Exploit:** open `wss://<api>/voice/ws` and send `{"type":"start","metadata":{"householdId":"<id from GET /households>","callId":"x"}}`.
  - The agent reads the household's address back.
  - Each turn rewrites the resident's needs record and creates or closes their ride request.
  - Each turn spends paid model calls.
- **Why it's new:** while Cartesia hosted the agent, this socket was not public.

**S2. Phone numbers are served to anyone.**
- **Where:**
  - `api/routes/households.py:16-19`: `GET /households` returns every field.
  - `api/routes/ride_requests.py:25,31`: `GET /requests/open` embeds the full household.
  - `api/routes/vehicles.py:26-28`: `GET /vehicles`.
  - `api/live.py:70+` (`events_for_change`): `/live` broadcasts full household and vehicle documents.
- **What leaks:** `phone`, `standInPhone` and `phoneKey`. That includes kiosk visitors' and volunteer drivers' real numbers, pushed live to any listener.
- **Why it matters:** the code already treats phones as private (`/persona` is token-gated, and `GET /calls` leaves `phone` out), but these four paths don't. No web screen reads `phone` from them; checked in `web/app`, `web/components`, `web/lib`.
- **Not tracked:** PRODUCT-CLEANUP only lists `GET /calls*`.

### Medium

**S3. The kiosk can take over a real resident's household.**
- **Where:** `api/routes/calls.py:82-134`.
- **Problem:** `POST /calls/kiosk` doesn't check that the household is simulated. It replaces the phone with the caller's number, wipes the record, closes an unaccepted request, forces `realCalls` on and dials.
- **Status:** closed. `POST /calls/kiosk` and `/try` were removed on `chore/remove-hackathon` (`test_the_kiosk_is_gone`).

**S4. Already tracked in docs/PRODUCT-CLEANUP.md, and exploitable as configured in `render.yaml`.** Prompt 2 in docs/CLAUDE-CODE.md (`fix/lock-down-endpoints`) closes these:
- `POST /calls/dial` with no auth places real calls (`api/routes/calls.py:146-154`).
- `GET /calls*` with no auth returns transcripts, addresses and needs records (`api/routes/calls.py:46-67`).
- The sim router is registered in prod (`api/main.py:57`): `/sim/seed` replaces the world, and `/sim/control` turns on auto-approve and real calls.
- Open writes to `/assignments/*`, `/vehicles/*`, `/plans/solve`, `/roads/closures` and `/zones/{id}/drill*`.
  - **Also open, missing from PRODUCT-CLEANUP:** `/requests/{id}/close` and `/requests/{id}/escalate` (`api/routes/ride_requests.py:38-63`).
- The default `INTERNAL_TOKEN` (`api/core/config.py:56`) is accepted in prod. If it's left unset on Render, `/agent/*`, `/persona/*` (the phone directory) and `POST /zones/{id}/status` open to anyone.
- The `CORS_ORIGINS=*` default (`api/core/config.py:57`). Low impact: no credentials are sent.
- **Status:** closed on `feat/auth-roles`. Every route has a row in the access table (`api/core/access.py`; a route without one is refused): `/calls*`, `/assignments/*`, `/vehicles/*`, `/plans/solve`, `/roads/closures` and `/requests/{id}/close|escalate` need a signed-in operator or admin (drivers only on their own vehicle). The sim router isn't registered in prod (`chore/gate-sim`), `/zones/{id}/drill*` went in Phase 1, and prod refuses to start with the default `INTERNAL_TOKEN` or `CORS_ORIGINS=*`. Tests: `test_access.py::test_access_matrix`, `test_config.py`, `test_core.py::test_prod_has_no_sim_routes`.

### Dependencies

**S5. Web dev/build dependencies, `web/pnpm-lock.yaml`.** Real risk is low because none of these runs on user input in production, but the fix is cheap.

| Package | Via | Advisories | Fixed in |
|---|---|---|---|
| `postcss` ≤8.5.22 | `next` 15 | 2 high (GHSA-6g55-p6wh-862q, GHSA-r28c-9q8g-f849), 2 moderate | 8.5.23 (`next` 16 ships it; 15 doesn't) |
| `cross-spawn` <7.1.1 | `eslint` | 1 critical, 2 high (Windows only) | 7.1.1 |
| `minimatch` ≤11.0.7 | `eslint-config-next` → `@typescript-eslint` | 2 moderate | 11.0.8 |

**S6. `litellm` 1.84.0, `api/uv.lock`.**
- **Advisories:** PYSEC-2026-4066 / CVE-2026-84377, GHSA-hhww-mrg2-969h, GHSA-g5ff-637f-6q2m.
- **Why it's installed:** only because `cartesia-line` requires it, and that package caps it at `<=1.84`.
- **Why it's accepted for now:** all three advisories are in the LiteLLM proxy server, which we don't run. No code in `api/` or `voice/` imports `litellm`, and the SDK imports it only in `line.llm_agent`, which we don't use.
- **Revisit:** when `cartesia-line` lifts the cap.

**S7. This machine's Node.js 22.23.2 is vulnerable.** It's affected by CVE-2026-111497 (RCE in the Brotli decoder). Upgrade to 22.23.4 or later. CI uses `setup-node` with `node-version: 22`, which resolves to the latest 22.x.

### Low and false positives

**S8. Bandit:**
- B324 SHA1 at `api/agent/dialer.py:170` and `api/agent/standin.py:111` derives deterministic demo numbers, not security values. Mark them `usedforsecurity=False` to clear the noise.
- B311 `random` in `api/sim/*` and `api/hazard/spread.py` is simulation.
- B603/B607 at `api/sim/compare.py:462` is a fixed `git rev-parse` argv with no shell.
- B101 at `api/dispatch/batch.py:91` is an internal invariant.
- B110 at `api/routes/persona.py:122` is a deliberate ignore of an already-revoked offer.

**S9. The Cartesia SDK logs its full start message at INFO.** That includes the per-call `agent_token`, so it reaches Render logs (`line/voice_agent_app.py:243`, third-party code). Low impact; noted for the logging work.

**S10. `INTERNAL_TOKEN` can act as any household (follow-up, contract change).** `/agent/start` falls back to the `householdId` and `callId` the caller sends when Cartesia's call id matches no call we placed (`api/routes/agent.py:36-54`), and `/agent/turn` doesn't check that the pair matches a started call. So the token, or now the voice key, is "act as any household". Fix: resolve the household on the server only (from `cartesiaCallId` or the caller's number), drop the id fallback outside dev/test, and update `docs/CONTRACT.md` for `/agent/*`.
- **Status:** closed on `feat/auth-roles`. Outside dev and test, `/agent/start` resolves the household on the server only (our call by `cartesiaCallId`, then the caller's number) and ignores the ids in the body; `/agent/turn` takes turns only for a call `/agent/start` recorded for that household. Tests: `test_agent.py::test_start_ignores_body_household_in_prod`, `test_start_resolves_inbound_by_caller_phone_in_prod`.

**S11. The default token is hardcoded a second time** at `api/agent/chat.py:68`, instead of reading `get_settings().internal_token`. Fold it into Prompt 2's "refuse the default token in prod".
- **Status:** closed on `feat/auth-roles`. `api/agent/chat.py` reads `get_settings().internal_token`, and prod refuses to start with the default.

**S12. A volunteer with no name is shown as "You (…1234)"** (`api/routes/vehicles.py:212`): the last four digits of their phone, on every open read and `/live`. It looks deliberate (so a visitor can find their car), so it's a product call. A digit-free default would close it.

**S13. Phone numbers aren't verified (follow-up, Phase 3).** A resident types their own number on `/me` and nothing checks they hold it. So an inbound call is bound to a household by number only when exactly one real household holds it (`api/routes/agent.py` `household_by_phone`; shared numbers are an unknown caller, logged with a count only), and `/persona` never releases a signed-in resident's household because another house claimed their number (`api/persona.py`). **Number verification (a code sent by text, or a call-back) is required before real dialing** to self-registered households. Tests: `test_agent.py::test_start_binds_a_shared_number_to_no_household`, `test_persona.py::test_moving_a_number_never_releases_a_residents_own_household`.

**Ops views of residents' data (`audit` collection, `api/core/audit.py`).** Each read of residents' data by ops writes who saw which households (never the data). Views that showed nobody write nothing; `GET /vehicles` (cars only) isn't audited; a polled run writes at most one doc per operator, car and 10-minute window; docs expire after 90 days. See CONTRACT §2 Access.

**Checked and found safe:**
- The token check uses `hmac.compare_digest` (`api/core/auth.py:12`).
- No NoSQL injection: params are typed and bodies are Pydantic models with scalar fields.
- No SSRF: fetch targets come from settings.
- No path traversal: scenario names are `Literal`.
- No `eval`, `pickle` or `yaml.load`.
- Both `dangerouslySetInnerHTML` uses are constant content (`web/app/layout.tsx:38`, `web/app/landing/ShareQR.tsx:26`).
- `ci.yml` puts no untrusted event input into `run:`.
- The root `.dockerignore` keeps `.env` files out of the image.

## Dead code

There is very little: ruff is clean at `F401,F841,ERA`, and vulture at 80% finds nothing real. The big removals are hackathon features, already listed in docs/PRODUCT-CLEANUP.md Phase 1 (Prompt 3). They aren't repeated here.

**D1. Vulture false positives.** `with_tiger` at `api/tests/test_fire.py:93,112` is a pytest fixture requested for its side effect.

**D2. knip "unused exports" are all used inside their own file**, so the code is live and only the `export` keyword is unneeded:
- `mapLink` (`web/app/driver/Driver.tsx:47`)
- `NavPill`, `useAnimatedNumber` (`web/components/ui.tsx:46,128`)
- `TRAIL_MIN`, `SELF_TRAIL_MIN`, `at`, `slice`, `fireRing`, `P3`, `Prepared` (`web/lib/evac.ts`)
- `setThemeMode` (`web/lib/theme.ts:29`)
- `LiveEvent` (`web/lib/live.ts:12`)

The fix is to drop `export` so the module surface is honest.

**D3. knip dependency notes.**
- "Unused `eslint-config-next`" is a false positive: `eslint.config.mjs` loads it by name through `FlatCompat`.
- "Unlisted `postcss`": `postcss.config.mjs` runs under the copy `next` brings in. Listing it is only needed to pin the S5 fix.

## Duplicates

The overall level is low: 107 duplicated lines out of 25,249 (0.42%).

| # | Clone | Lines | Action |
|---|---|---|---|
| P1 | `api/sim/metro.py:311-326` ↔ `api/sim/seed.py:286-301` (simulated household document) | 16 | Extract one builder in `api/sim/`. The sim stays as the test harness (PRODUCT-CLEANUP Phase 2) |
| P2 | `api/tests/test_dedupe_kiosk.py:105-120` ↔ `api/tests/test_persona.py:19-34` (fake Cartesia call fixture); `api/tests/test_callbacks.py:25-40` ↔ `api/tests/test_dialer.py:16-29` (fast-settings fixture) | 16 + 16 | Move each to a shared fixture in `api/tests/conftest.py` |
| P3 | `api/tests/test_callbacks.py:45-53` ↔ `:126-134`; `api/tests/test_assignments.py:96-104` ↔ `api/tests/test_progress.py:135-143` | 9 + 9 | Fold into helpers in `api/tests/factories.py` if the P2 work touches them; otherwise leave |
| P4 | `web/app/globals.css:70-92` ↔ `:93-115` (dark theme tokens) | 23 | **Keep.** The same tokens serve the system dark mode (inside `@media`) and the manual toggle (`[data-theme=dark]`). CSS can't share one block across both without a build step |
| P5 | `web/app/try/page.tsx:359-371` ↔ `:388-400`; `web/app/console/Evacuation.tsx:187-199` ↔ `web/app/results/page.tsx:185-197` | 13 + 13 | **Skip.** `/try` and `/results` are being removed (PRODUCT-CLEANUP Phase 1) |

## Fix plan

Small branches in order, each stacked on the one before. Each runs `verify` before it's committed, and nothing is pushed without asking.

1. **`fix/voice-auth` (S1).**
   - The phone agent is served only under a secret path, `/voice/<VOICE_KEY>`, so `cartesia connect --url https://<api>/voice/<VOICE_KEY>` works however Cartesia builds its `/chats` and `/ws` URLs.
   - The API refuses to start with `VOICE_MOUNT=true` and no `VOICE_KEY` (at least 32 ASCII letters or digits). `VOICE_KEY` is added to `render.yaml` as `sync: false`.
   - Tests: the wrong key gets a 404, and there's no mount without a key.
   - The key is redacted from uvicorn's request and websocket log lines and the API's error log; Render's own HTTP request logs still show it. Rotate it by changing the env var and re-running `cartesia connect`.
2. **`fix/private-phones` (S2).**
   - One allow-list helper drops `phone`, `standInPhone` and `phoneKey` from `GET /households`, `GET /requests/open`, `GET /vehicles`, and the `household.updated` / `vehicle.updated` events on `/live`.
   - Tests assert that none of those responses contains a phone. `docs/CONTRACT.md` is updated.
3. **`fix/dep-advisories` (S5, S8).**
   - pnpm `overrides` for `postcss>=8.5.23`, `cross-spawn>=7.1.1` and `minimatch>=11.0.8`, then `pnpm audit` clean, plus lint, typecheck and build.
   - `usedforsecurity=False` on the two SHA1 calls.
   - Remove the three `pnpm.overrides` in `web/package.json` after the `next` / `eslint-config-next` 16 upgrade (its own `feat/` branch). Drop them one at a time and run `pnpm audit` after each, because the new `@typescript-eslint` may still want vulnerable `minimatch` 10. `engines.node >=20` is there because `minimatch` 11 needs Node 20+. Later, `chore/ci-audit`: run `pnpm audit` and `pip-audit` in CI (non-blocking or weekly, with S6 ignored by id), so the next advisory isn't caught by hand.
   - S6 is accepted with the reason above. S7 is your machine.
4. **Not in this audit's branches (S3, S4, S10, S11):** all closed since. S3 on `chore/remove-hackathon`; S4 (with `/requests/{id}/close|escalate`), S10 and S11 on `feat/auth-roles`.
5. **`chore/dead-code` (D2):** drop the 12 needless `export`s in `web/`. Later, after PRODUCT-CLEANUP Phase 1 removes `/try` and `/results`: add `web/knip.json` (ignore the two D3 false positives) and a `knip` step in CI so unused exports don't creep back.
6. **`refactor/dedupe` (P1, P2):** one simulated-household builder in `api/sim/`, and the two shared test fixtures in `conftest.py`.
