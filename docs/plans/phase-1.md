# Phase 1: Remove the Hackathon Code — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove everything that existed only for the hackathon, and stop loading the simulation routes in prod, without breaking the 97% mobility test or the evals.

**Architecture:** Two branches, two PRs.
- `chore/remove-hackathon` (Tasks 1–8) deletes pages, modules, settings and wording.
- `chore/gate-sim` (Tasks 9–10) registers `api/routes/sim.py` only when `ENV != prod`, and hides the web sim controls when `/health` reports `env: prod`.

The simulation engine (`api/sim/*`, stand-ins, the evacuation replay) stays: Phase 4 turns it into the demo workspace.

**Tech Stack:** FastAPI, pydantic-settings, pytest (mock Mongo and real Mongo), Next.js 15, Tailwind, Playwright for screenshots.

**Spec:**
- docs/prompts/full-product.md §Phase 1
- docs/PRODUCT-CLEANUP.md §Phase 1, §Phase 2

## Global Constraints

- **The kiosk goes entirely:** remove the old `/try` kiosk (`POST /calls/kiosk`, `web/app/try/`). It is not kept as a dev-only page (prompt overrides PRODUCT-CLEANUP §2; AUDIT S3).
- **Keep the simulation engine.** `api/sim/*`, `api/agent/standin.py`, `scripts/drive_test.py`, `evals/`, `data/personas.json` and `data/scenario*.json` all stay.
- **Gate the sim routes:** load them only when `ENV != prod`.
- **Model routing becomes one route:** Claude Haiku 5.5 (`claude-haiku-5-5`), then the rule interpreter.
  - Remove `GEMINI_*`, `CLAUDE_PROVIDER`, `BEDROCK_*`, `AWS_*`, `ALLOW_PAID_MODELS` and `FIRMS_MAP_KEY`.
  - Rename `claude_fallback_model` to `claude_model`.
- **Simulations, stand-in calls and evals never call a paid model.** This stays structural: `interpret(use_models=False)`.
- **Contract:** CONTRACT.md changes in the same PR as any endpoint, field or event it lists. Every removal is stated in the PR body.
- **Honesty:** no product claims from simulation numbers. Keep "not an official emergency service".
- **UI:**
  - Wording goes through `design:ux-copy`.
  - Screenshots at 390 px and 1440 px for every changed page.
  - Keep the existing look (no redesign in this phase).
- **Checks before each PR:** `verify` (API on mock and real Mongo, web lint and typecheck), `/code-review`, `/security-review`, `/simplify`.

## Review Focus

1. **Old documents in Mongo** with fields from removed features: a fire run with `store: "tiger"`, a call turn with `interpreter: "gemini"`, a zone with drill or TinyFish fields. Reads must not crash; a Tiger fire run replays from the model. Test added in Task 3.
2. **Prem's `.env` still has the old variables.** It sets `ALLOW_PAID_MODELS` and `CLAUDE_FALLBACK_MODEL`.
   - Settings must still load.
   - `CLAUDE_FALLBACK_MODEL` must still be honored, through an alias of `claude_model`.
   - Test added in Task 4.
3. **`ANTHROPIC_API_KEY` set, stand-in call running.** It must still use the rules with no Claude request, now that `ALLOW_PAID_MODELS` is gone. Test added in Task 4.
4. **`ENV=prod`:**
   - `/sim/*` returns 404, while `/health`, `/households` and `/live` still work.
   - The web console doesn't error when the sim endpoints are missing.

   Tests added in Tasks 9 and 10.
5. **Old links** to `/try`, `/results`, `/system`, `/drill` and `/report` should show the normal Next.js 404 page and nothing broken. Checked in Task 7's browser pass.

---

## Branch `chore/remove-hackathon`

### Task 1: Remove the judges' pages and pitch numbers

**Files:**
- Delete:
  - `web/app/results/`
  - `web/app/system/`
  - `web/app/report/`
  - `web/app/landing/TechMarquee.tsx`
  - `api/routes/system.py`
  - `api/sim/compare.py`
  - `api/tests/test_compare.py`
  - `api/tests/test_system.py`
  - `data/sim-results.json`
  - `data/eval-results.json`
- Modify:
  - `api/main.py`: drop `system` from `ROUTERS`.
  - `web/app/page.tsx`: drop the TechMarquee.
  - `web/lib/api.ts`: drop the `/system/metrics` client and its types.
  - `scripts/smoke.py`: check `/health` instead of `/system/metrics`.
  - `evals/run.py`: write only `evals/results.json`, not `data/eval-results.json`.
  - `docs/simulation.md`: remove the impact claims and keep the engine description.
  - `data/README.md`
  - `api/sim/README.md`

**Interfaces:**
- Produces: `GET /system/metrics` no longer exists. Nothing else in the web app calls it.

- [ ] **Step 1: Write the failing test** in `api/tests/test_core.py`:

  ```python
  async def test_pitch_endpoints_are_gone(client):
      assert (await client.get("/system/metrics")).status_code == 404
  ```

- [ ] **Step 2: Run it and confirm it fails.** `cd api && uv run pytest tests/test_core.py::test_pitch_endpoints_are_gone` should fail with 200 ≠ 404.
- [ ] **Step 3: Delete and modify** the files listed above.
- [ ] **Step 4: Run the checks.**
  - `cd api && uv run ruff check . && uv run pytest` passes.
  - `cd web && pnpm lint && pnpm typecheck` passes.
  - `git grep -n "system/metrics\|sim-results\|TechMarquee" -- ':!docs/prompts' ':!docs/AUDIT.md' ':!docs/PRODUCT-CLEANUP.md' ':!docs/plans'` finds nothing.
- [ ] **Step 5: Commit** with message `chore: remove the judges' results, system and report pages and pitch numbers`.

### Task 2: Remove zonewatch, the drill page and TinyFish

**Files:**
- Delete:
  - `api/agent/zonewatch.py`
  - `api/tests/test_zonewatch.py`
  - `web/app/drill/`
- Modify:
  - `api/routes/zones.py`: remove `/zones/{id}/drill*` and `/zones/county-check`. Keep `POST /zones/{id}/status`.
  - `api/workers.py`: drop the zonewatch worker.
  - `api/hazard/zones.py`
  - `api/models/world.py`: drop the TinyFish fields.
  - `api/core/config.py`: drop `tinyfish_*`, `county_page_url` and `public_web_url`.
  - `api/tests/conftest.py`: drop `TINYFISH_API_KEY` from the blanked keys.
  - `web/app/console/Console.tsx`: drop the TinyFish and drill bits.
  - `web/components/ui.tsx`: drop the drill nav link.
  - `web/app/landing/Site.tsx`: drop the drill link.
  - `web/README.md`
  - `api/agent/README.md`
  - `api/hazard/README.md`

**Interfaces:**
- Produces: `POST /zones/{id}/status` is unchanged. This is the hook a real alert feed will use later.

- [ ] **Step 1: Write the failing test** in `api/tests/test_core.py`:

  ```python
  async def test_drill_and_county_check_are_gone(client, db):
      assert (await client.post("/zones/zone_x/drill", headers=AUTH)).status_code in (404, 405)
      assert (await client.get("/zones/county-check")).status_code in (404, 405)
  ```

  Also keep or add a test that `POST /zones/{id}/status` still changes a zone's status.
- [ ] **Step 2: Run it and confirm it fails.**
- [ ] **Step 3: Delete and modify** the files listed above.
- [ ] **Step 4: Run the checks.**
  - The API suite and the web checks pass.
  - `git grep -in "tinyfish\|zonewatch\|county_page\|public_web_url\|county-check"`, outside the excluded docs, finds nothing.
- [ ] **Step 5: Commit** with message `chore: remove zonewatch, the drill page and TinyFish`.

### Task 3: Remove Tiger Data

**Files:**
- Delete:
  - `api/hazard/tiger.py`
  - the Tiger tests in `api/tests/test_fire.py`
- Modify:
  - `api/hazard/fire.py`: fire runs are always `store: "model"`, and the read path never asks Tiger.
  - `api/main.py`: drop `tiger.close()`.
  - `api/routes/hazards.py`: update the docstring.
  - `api/core/config.py`: drop `tiger_*`.
  - `api/tests/conftest.py`: drop `TIGER_DATABASE_URL`.
  - `.github/workflows/ci.yml`: drop the TimescaleDB service and `TIGER_TEST_URL`.
  - `web/app/console/FireReplay.tsx`: drop the "TIGER DATA" badge and keep "MODEL".
  - `api/hazard/README.md`
  - `infra/README.md`

**Interfaces:**
- Produces: the fire replay's `source` field is always `"model"`.
- **CONTRACT change:** `source: "tiger"` is no longer sent.

- [ ] **Step 1: Write the failing test** in `api/tests/test_fire.py`, covering Review Focus 1:

  ```python
  async def test_an_old_tiger_fire_run_replays_from_the_model(db):
      # insert a fire-run doc with store="tiger" (shape as fire.py writes it today)
      # → reading it at a time after ignition returns a ring with source == "model", no exception
  ```

- [ ] **Step 2: Run it and confirm it fails.** It errors or returns `"tiger"`, depending on whether the Tiger import is configured.
- [ ] **Step 3: Implement the change** in `api/hazard/fire.py`: ignore `store` on read, and always model the ring.
- [ ] **Step 4: Run the checks.** The API suite passes, both locally and with `MONGODB_TEST_URI`. No `TIGER` remains outside the excluded docs.
- [ ] **Step 5: Commit** with message `chore: remove Tiger Data; fire runs replay from the model`.

### Task 4: One model route (Claude Haiku 5.5, then rules)

**Files:**
- Modify:
  - `api/core/config.py`:
    - Remove `gemini_*`, `claude_provider`, `bedrock_*`, `aws_*`, `allow_paid_models` and `firms_map_key`.
    - Rename the field: `claude_model: str = Field("claude-haiku-5-5", validation_alias=AliasChoices("CLAUDE_MODEL", "CLAUDE_FALLBACK_MODEL"))`.
    - Remove the "team said no paid models" comment.
  - `api/agent/interpreter.py`:
    - `interpret()` order: Claude (when `anthropic_api_key` is set) → rules.
    - Remove `_gemini` and `GEMINI_TIMEOUT_S`.
    - `source` is `"claude"` or `"rules"`.
    - `use_models=False` behaves as today.
  - `api/agent/dedupe.py`: remove the Gemini embeddings and keep the address rule.
  - `api/agent/standin.py`: docstring only.
  - `evals/run.py`: remove the Gemini judge. `--judge claude` stays by hand only, and no judge runs by default.
  - `api/tests/conftest.py`: drop `GEMINI_API_KEY` and `FIRMS_MAP_KEY` from the blanked keys.
  - `api/tests/test_agent.py`
  - `api/tests/test_dedupe_kiosk.py`
  - `api/tests/test_dialer.py`
  - `api/tests/test_progress.py`: the `AWS_` usage.
  - The `fast_dialer` fixture: drop `gemini_api_key`.
  - `web/app/calls/CallDetail.tsx`: the interpreter label type is `"claude" | "rules"`. Old `"gemini"` turns still display.
  - `render.yaml`: drop `ALLOW_PAID_MODELS`, and rename `CLAUDE_FALLBACK_MODEL` to `CLAUDE_MODEL`.
  - `.env.example`
  - `evals/README.md`
  - `api/agent/README.md`

**Interfaces:**
- Produces:
  - `Settings.claude_model: str`
  - `interpret(...)` with the same signature. `Interp.source` is in `{"claude", "rules", "none"}`.

- [ ] **Step 1: Write the failing tests** in `api/tests/test_agent.py`:

  ```python
  def test_old_env_name_still_sets_the_model(monkeypatch):      # Review Focus 2
      monkeypatch.setenv("CLAUDE_FALLBACK_MODEL", "claude-x")
      monkeypatch.setenv("ALLOW_PAID_MODELS", "true")           # still in Prem's .env: must not break loading
      assert Settings().claude_model == "claude-x"

  def test_default_model_is_haiku():
      assert Settings().claude_model == "claude-haiku-5-5"

  async def test_stand_in_turns_never_call_claude_even_with_a_key(db, monkeypatch):   # Review Focus 3
      # set anthropic_api_key="sk-test"; patch interpreter._claude to fail the test if called;
      # run one stand-in session turn → interpreter source == "rules"

  async def test_live_turn_uses_claude_when_a_key_is_set(monkeypatch):
      # anthropic_api_key set, _claude patched to return a valid dict → source == "claude"
  ```

- [ ] **Step 2: Run them and confirm they fail.** `claude_model` doesn't exist yet, and Claude needs `allow_paid_models` today.
- [ ] **Step 3: Implement the changes** in `config.py` and `interpreter.py`, then make the other listed modifications.
- [ ] **Step 4: Run the checks.**
  - The API suite passes.
  - `git grep -in "gemini\|bedrock\|claude_provider\|allow_paid\|firms_map\|AWS_"`, outside the excluded docs and the lockfiles, finds nothing.
  - `uv run python evals/run.py` (free rules, no judge) still finishes and writes `evals/results.json`.
- [ ] **Step 5: Commit** with message `chore: one model route, Claude Haiku 5.5 then rules; drop Gemini, Bedrock, FIRMS`.

### Task 5: Remove the `/try` kiosk

**Files:**
- Delete: `web/app/try/`
- Modify:
  - `api/routes/calls.py`: remove `POST /calls/kiosk`.
  - `web/lib/api.ts`: remove the kiosk client.
  - `web/app/console/MapView.tsx`: remove the kiosk references.
  - `api/persona.py`: remove the kiosk-only paths.
  - `api/sim/seed.py`: comment only. `_free_id` stays, because ids taken by earlier kiosk visits still exist in dev databases.
  - `api/tests/test_dedupe_kiosk.py`: rename to `test_dedupe.py` and keep only the dedupe tests.
  - `api/tests/test_persona.py`: drop the kiosk and try-it tests, and keep the persona tests.
  - `api/tests/test_sim.py`
  - `README.md`
  - `web/README.md`
- Keep: `place_visitor` in `api/routes/_util.py`. `POST /vehicles/volunteer` still uses it until Phase 2's sign-up.

**Interfaces:**
- Produces:
  - `POST /calls/kiosk` no longer exists.
  - **CONTRACT change:** the kiosk endpoint and its "real calls back on" side effect are removed.

- [ ] **Step 1: Write the failing test** in `api/tests/test_core.py`:

  ```python
  async def test_the_kiosk_is_gone(client, db):
      hh = await make_household(db, simulated=False, phone="+14805551234")
      r = await client.post("/calls/kiosk", json={"householdId": hh["_id"], "phone": "+14805550000"})
      assert r.status_code in (404, 405)
      assert (await db.households.find_one({"_id": hh["_id"]}))["phone"] == "+14805551234"   # AUDIT S3
  ```

- [ ] **Step 2: Run it and confirm it fails.**
- [ ] **Step 3: Delete and modify** the files listed above.
- [ ] **Step 4: Run the checks.**
  - The API suite and the web checks pass.
  - `/vehicles/volunteer` tests still pass.
  - `git grep -in "kiosk"` finds only `docs/AUDIT.md`, `docs/PRODUCT-CLEANUP.md` and `docs/plans`.
- [ ] **Step 5: Commit** with message `chore: remove the /try kiosk (closes AUDIT S3)`.

### Task 6: Remove the four-person workflow

**Files:**
- Delete:
  - `scripts/github-setup.sh`
  - `scripts/release.sh`
  - `.github/pull_request_template.md`
- Modify:
  - `CONTRIBUTING.md` and `AGENTS.md`:
    - Remove the team sections.
    - Change `develop` and `staging` to `main`.
    - Keep every product and safety rule word for word.
  - `.claude/skills/release/SKILL.md`: remove the FIRMS mention.
- `CLAUDE.md` is not touched. It is Prem's file. Its "differs from AGENTS.md" notes become redundant but stay harmless.

- [ ] **Step 1: Check what refers to these files.** `git grep -n "github-setup\|release.sh\|pull_request_template\|develop\b\|staging"` should list only the files above.
- [ ] **Step 2: Edit them.** Then `git diff --stat` should show only those files.
- [ ] **Step 3: Commit** with message `chore: drop the four-person workflow; main is the only branch`.

### Task 7: Rewrite the hackathon wording (UI)

**Files:**
- `web/app/landing/Site.tsx`:
  - `:61`: "hackathon prototype" becomes a plain "not an official emergency service" line.
  - `:97`: remove "Built in 24 hours…".
- `web/app/about/page.tsx:86`: same as `Site.tsx:97`.
- `web/app/page.tsx`:
  - `:77`: remove the tech list.
  - `:211`: remove "…and judges".
  - `:182`: rework the "98%" figure.
- `web/app/landing/Hero.tsx:100`: rework the "98%" figure.
- `infra/README.md:75`: remove "MongoDB prize".

Line numbers are from `docs/PRODUCT-CLEANUP.md` and may have moved.

**The "98%" figures:** either remove them, or label them "in our simulation of 6,000 homes", with a link to `docs/simulation.md`. Prem decides; see the questions in the report.

- [ ] **Step 1: Draft the copy.** Run `design:ux-copy` on the six strings: plain language, around grade 6–8, nothing a real fire could break.
- [ ] **Step 2: Apply the copy.** Then `cd web && pnpm lint && pnpm typecheck` should pass.
- [ ] **Step 3: Check in the browser** with Playwright on `pnpm dev`:
  - Screenshots of `/` and `/about` at 390 px and 1440 px.
  - `/try`, `/results`, `/system`, `/drill` and `/report` show the 404 page (Review Focus 5).
  - No overflow and no overlap.
- [ ] **Step 4: Commit** with message `chore(web): replace hackathon wording`.

### Task 8: Docs, env and PR

**Files:**
- `docs/CONTRACT.md`: every removed endpoint and field, plus `claude_model`.
- `docs/ARCHITECTURE.md`
- `docs/MIGRATION.md` §3: the variable table.
- `.env.example`
- `README.md`
- `docs/PRODUCT-CLEANUP.md`: tick Phase 1.
- `docs/AUDIT.md`: mark S3 closed.

- [ ] **Step 1: Edit the docs.** Then `git grep -n` for each removed variable name in `docs/MIGRATION.md`, `.env.example` and `render.yaml` should find nothing.
- [ ] **Step 2: Run the checks:**
  - `verify`, with the API on mock and real Mongo, plus web lint, typecheck and build;
  - `/code-review`
  - `/security-review`
  - `/simplify` on the changed files.

  Fix and re-run until clean.
- [ ] **Step 3: Ask Prem, then push the branch and open the PR.** The PR body lists every removed endpoint, field and setting.

---

## Branch `chore/gate-sim` (from `main` after the first PR merges)

### Task 9: Load the sim routes only when `ENV != prod`

**Files:**
- Modify: `api/main.py`: `create_app()` includes `routes.sim.router` only when `s.env != "prod"`.
- Test: `api/tests/test_core.py`

**Interfaces:**
- Produces: in prod, every `/sim/*` path returns 404. `/health` keeps `env`, which the web app reads in Task 10.

- [ ] **Step 1: Write the failing tests** (Review Focus 4):

  ```python
  async def test_prod_has_no_sim_routes(monkeypatch):
      # Settings with env="prod", internal_token="x"*32, cors_origins="https://a.example.test"; create_app()
      # → POST /sim/seed, GET /sim/evacuation, POST /sim/drive-test, GET /sim/control: all 404
      # → GET /health 200 with env == "prod"; GET /households 200

  async def test_dev_keeps_sim_routes(client):
      assert (await client.get("/sim/control")).status_code != 404
  ```

- [ ] **Step 2: Run them and confirm the prod test fails.**
- [ ] **Step 3: Implement** the conditional include in `create_app()`.
- [ ] **Step 4: Run the checks.** The API suite passes, including the evacuation test (`mobilityOutBeforeFire >= 0.97`).
- [ ] **Step 5: Commit** with message `feat(api): load the simulation routes only outside prod`.

### Task 10: Hide the web sim controls in prod

**Files:**
- Modify:
  - `web/lib/api.ts`: add `health(): Promise<{ ok: boolean; env: string; version: string; gitSha: string }>`, unless it already exists.
  - `web/app/console/Console.tsx`: hide the seed, census, drive-test and stand-in controls when `env === "prod"`.
  - `web/app/console/Evacuation.tsx` and `web/app/HeroMap.tsx`: when `env === "prod"`, don't call `/sim/evacuation`. The hero keeps its gradient.
  - `docs/CONTRACT.md`: the sim routes are dev only.
  - `docs/ARCHITECTURE.md`

**Interfaces:**
- Consumes: `GET /health` → `env`.

- [ ] **Step 1: Write the failing check** as a Playwright spec at `web/e2e/prod-hides-sim.spec.ts`:
  - Mock `/health` to return `env: "prod"`, and make `/sim/*` return 404.
  - Assert that the console shows no seed or drive-test button.
  - Assert that no request goes to `/sim/`.
  - Assert that the page has no console errors.
- [ ] **Step 2: Run it and confirm it fails.**
- [ ] **Step 3: Implement** the changes listed above.
- [ ] **Step 4: Run the checks.**
  - The spec passes.
  - `pnpm lint && pnpm typecheck && pnpm build` passes.
  - Screenshots of `/console` at 390 px and 1440 px, in dev and with prod mocked.
- [ ] **Step 5: Run the pre-PR checks.** Run `verify`, `/code-review`, `/security-review` and `/simplify`. Then ask Prem, and push and open the PR.
