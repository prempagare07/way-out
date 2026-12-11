# Phase 2: Accounts, Login and Roles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every person signs in with WorkOS AuthKit and gets exactly one of four roles. The API enforces a route-by-role table on every route and on `/live`, and the open writes from AUDIT S4, S10 and S11 are closed.

**Architecture:**
- **Web:** the Next.js app runs AuthKit (hosted sign-in, sealed session cookie). Browser code sends the WorkOS access token to the FastAPI API as `Authorization: Bearer`.
- **API:** verifies the token against WorkOS's JWKS. It reads the role from the token's `role` claim, which WorkOS sets from the user's membership in one Way Out organization.
- **Access:** one access table in the API decides who may call each route. Handlers add ownership checks (a driver's own vehicle, a resident's own household).
- **WorkOS writes:** the API alone writes memberships, roles and invitations, through WorkOS's REST API.

**Tech Stack:**
- FastAPI, PyJWT, httpx and MongoDB.
- Next.js 15 with `@workos-inc/authkit-nextjs`.
- Playwright.

**Spec:** `docs/prompts/full-product.md` §Phase 2 (plus Ground rules). Phase 1 report: `docs/plans/phase-1-report.md`.

**Branch:** `feat/auth-roles` from `main` (`8f795b3`). One PR.

## Decisions (made in brainstorming; Prem confirms with this plan)

1. **WorkOS AuthKit, not self-hosted.**
   - **What WorkOS covers:** up to 1M monthly active users are free, and email codes (magic auth), passwords, MFA and roles are included. Staging environments are free.
   - **What self-hosting would cost:** we'd store password hashes, send our own sign-in emails (a mail provider, likely paid) and build MFA.
   - **Why it matters here:** older users sign in more easily with an email code than with a password.
   - **What to stay off:** custom domain ($99/mo) and SSO connections ($125 each). Neither is needed.
2. **One WorkOS organization, "Way Out", per environment.**
   - WorkOS carries a `role` only for organization members.
   - Every user becomes a member, with one role; new members default to `resident`.
   - Its ID goes in a new API variable, `WORKOS_ORGANIZATION_ID`. This is the one variable not already in `.env`.
3. **Roles live in WorkOS, and the API checks role slugs.**
   - The WorkOS advice to check permissions applies to custom roles across many organizations. We have one organization and four fixed roles.
   - `admin` passes every `operator` check.
4. **Drivers apply, then get approved.**
   - A volunteer signs up as a resident with a pending driver application, stored in Mongo.
   - Approval does three things: it sets the WorkOS role to `driver`, creates their real vehicle, and records `vehicles.ownerUserId`.
   - **The role shows on their next session refresh:** `/welcome` refreshes, and so does the driver page on load.
   - `POST /vehicles/volunteer` goes away.
5. **`/live` authenticates with a first message, `{type:"auth", token}`**, never a URL query string, so tokens stay out of logs.
   - The API closes the socket when the token expires. The client reconnects with a fresh token.
6. **Rate limits:** only signed-in endpoints write new data, so the limit is per user ID, held in memory. Render free runs one instance.
   - The kiosk is already gone. Sign-up itself is rate-limited by WorkOS.
7. **Calling consent:**
   - A real household is called only when `consent.calls` is true. Simulated homes are exempt.
   - Prod has no real residents yet, so nothing that is called today loses calls.
8. **Off switch in prod:**
   - Operators get `GET` and `POST /ops/control` for `realCalls` and `fireZones`.
   - These are the two flags `/sim/control` used to own; this closes the Phase 1 gap.
9. **Address entry:** `/me` reuses the Photon address search from git history (`web/app/try/AddressSearch.tsx`, deleted in #1). Phase 3 swaps it for Google Places.

## Global Constraints

- Variable names are exactly `WORKOS_API_KEY`, `WORKOS_CLIENT_ID`, `WORKOS_COOKIE_PASSWORD`, `NEXT_PUBLIC_WORKOS_REDIRECT_URI` and `ADMIN_EMAILS`, plus the new `WORKOS_ORGANIZATION_ID` (API only). Never print their values.
- Roles are exactly `admin`, `operator`, `driver` and `resident`. Landing pages: `admin` → `/admin`, `operator` → `/console`, `driver` → `/driver`, `resident` → `/me`.
- Web routes are `/login`, `/signup` and `/callback`. Signed-out visitors to a protected page go to `/login`.
- There is no stakeholder login; `/demo` comes in Phase 4.
- Every screen meets WCAG 2.2 AA:
  - body text 16 px or larger;
  - 48 px tap targets on driver and resident screens;
  - full keyboard use;
  - nothing conveyed by color alone.
- Red only for fire or a person who needs help. One primary action per screen.
- shadcn/ui and Tailwind with `web/components/ui.tsx`. No new UI kit.
- **Dependencies:** `PyJWT[crypto]` (API: verify WorkOS access tokens), `@workos-inc/authkit-nextjs` and its peer `@workos-inc/node` (web: AuthKit). Nothing else.
- **Tokens:**
  - Issuer: `https://api.workos.com/user_management/{WORKOS_CLIENT_ID}`.
  - JWKS: `https://api.workos.com/sso/jwks/{WORKOS_CLIENT_ID}`.
  - There is no `aud` claim. Check that `client_id` equals `WORKOS_CLIENT_ID`.
- Ride status, ETAs and driver names still come only from `api/agent/templates.py`. Request status changes still go only through `api/requests.py:transition()`.
- **People's locations:** only the roles that need them see them, and every view by an operator or admin is audited.
- In prod the API refuses to start with the default `INTERNAL_TOKEN`, with `CORS_ORIGINS=*`, or without the WorkOS variables.

## Review Focus

1. **An access token expires during a driver's shift.** GPS posts and the `/live` socket recover on their own with a fresh token, and no position is silently dropped for more than one retry. Task 7 owns the test (`useApi` retries once after a 401; the socket reconnects after close 4401).
2. **Someone signs up with an `ADMIN_EMAILS` address they haven't verified.** They become a `resident`, never an `admin`. Task 4 owns the test.
3. **An operator approves a driver who is still signed in.** On the next page load the driver lands on `/driver` and sees their own vehicle. Until then they see "Approved. Open the driver page" on `/me`, never a 403 page. Tasks 4 and 8.
4. **A token from another WorkOS environment or client is replayed** (staging to prod), or is unsigned or uses `alg: none`. It gets a 401. Task 2.
5. **A driver puts another vehicle's ID in the URL or body.** They get a 403 on every vehicle and assignment route, and the attempt is audited. Task 3.

---

### Task 1: Prod refuses unsafe settings (S4 tail, S11)

**Files:**
- Modify: `api/core/config.py`, `api/agent/chat.py:68`
- Test: `api/tests/test_config.py` (create if missing)

**Interfaces:**
- Produces: `Settings.workos_api_key`, `workos_client_id`, `workos_organization_id`: `str = ""`; `Settings.admin_emails: str = ""` (comma-separated); `Settings.admin_email_set -> frozenset[str]` (lower-cased, trimmed).

- [ ] **Step 1: Write the failing tests:**
  - `test_prod_refuses_default_internal_token`: `Settings(env="prod", cors_origins="https://a.test", workos_* = "x")` with the default token raises `ValueError` mentioning `INTERNAL_TOKEN`.
  - `test_prod_refuses_cors_star`
  - `test_prod_needs_workos_settings`: any of the three WorkOS IDs empty raises.
  - `test_dev_allows_defaults`
  - `test_chat_reads_token_from_settings`: monkeypatch `get_settings().internal_token`, then assert that the header `chat.py` builds uses it.
- [ ] **Step 2: Run** `uv run --project api pytest api/tests/test_config.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** one `@model_validator(mode="after") _prod_is_locked` in `config.py`, and replace the `os.environ.get("INTERNAL_TOKEN", ...)` in `chat.py` with `get_settings().internal_token`.
- [ ] **Step 4: Run** the same command. Expected: PASS. Then run `scripts/verify.sh api`.
- [ ] **Step 5: Commit:** `fix(api): prod refuses the default token, CORS * and missing WorkOS settings`.

### Task 2: Verify WorkOS access tokens

**Files:**
- Create: `api/core/identity.py`
- Modify: `api/pyproject.toml` (add `PyJWT[crypto]`), `api/tests/conftest.py`
- Test: `api/tests/test_identity.py`

**Interfaces:**
- Produces:
  - `Role = Literal["admin","operator","driver","resident"]`
  - `@dataclass(frozen=True) Principal(user_id: str, role: Role | None, session_id: str, expires_at: datetime)`
  - `def verify_token(token: str) -> Principal`. It raises `Unauthenticated` (subclass of `HTTPException(401)`).
  - `async def current_principal(authorization: str = Header("")) -> Principal`
  - `async def optional_principal(...) -> Principal | None`
  - Test fixture `token_for(role: Role | None, user_id="user_test", **claims) -> str`, which signs with a test RSA key. `conftest` points the JWKS client at that key.

- [ ] **Step 0: Confirm the signing algorithm.** `curl -s https://api.workos.com/sso/jwks/$WORKOS_CLIENT_ID | jq '.keys[] | {kty, alg}'` against staging. Expected: `kty: RSA`, `alg: RS256`. If it shows anything else, stop and ask Prem.
- [ ] **Step 1: Write the failing tests:**
  - `test_valid_token_gives_principal`: `role="operator"`, `org_id=WORKOS_ORGANIZATION_ID`, so `Principal.role == "operator"`.
  - `test_other_org_has_no_role`: a different `org_id` gives `role is None`.
  - `test_wrong_issuer_401`
  - `test_wrong_client_id_401`
  - `test_expired_401`
  - `test_alg_none_401`
  - `test_hs256_with_public_key_401`
  - `test_unknown_role_slug_is_none`
  - `test_missing_header_401`
- [ ] **Step 2: Run** `uv run --project api pytest api/tests/test_identity.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement.**
  - Use `jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)` and `jwt.decode(..., algorithms=["RS256"], issuer=..., options={"require": ["exp","iat","sub","sid"]})`.
  - Then check that `claims["client_id"] == settings.workos_client_id`.
  - `role` counts only when `org_id == settings.workos_organization_id` and the slug is one of the four.
- [ ] **Step 4: Run.** Expected: PASS. Then run `scripts/verify.sh api`.
- [ ] **Step 5: Commit:** `feat(api): verify WorkOS access tokens (PyJWT: JWKS + RS256)`.

### Task 3: The access table, enforced on every route

**Files:**
- Create: `api/core/access.py`, `api/core/audit.py`
- Modify:
  - `api/main.py` (one app-level dependency)
  - `api/routes/vehicles.py`, `assignments.py`, `calls.py`, `ride_requests.py` (ownership checks, audit calls)
  - `api/routes/zones.py` (operator OR internal token)
  - `api/routes/vehicles.py` (delete `/volunteer`; `place_visitor` stays for `/persona`)
  - `docs/CONTRACT.md` (an "Access" table; delete the `/vehicles/volunteer` row)
- Test: `api/tests/test_access.py`. Existing tests that call open routes gain `headers=as_role("operator")`. The `client` fixture defaults to operator, and a separate `anon_client` fixture has no token.

**Interfaces:**
- Consumes: `current_principal`, `optional_principal`, `Principal` (Task 2); `require_internal_token` (existing).
- Produces:
  - `ACCESS: dict[tuple[str, str], Rule]`, keyed by (method, route path template).
  - `Rule = Literal["public","internal","internal_or_ops"] | frozenset[Role]`, with `OPS = frozenset({"operator","admin"})` and `ANY = all four roles`.
  - `async def enforce_access(request: Request) -> Principal | None`, an app dependency. It sets `request.state.principal`.
  - `def principal(request) -> Principal` (handler helper).
  - `async def owns_vehicle(db, p: Principal, vehicle_id: str) -> dict`: returns the vehicle or raises 403. Ops pass. A driver passes only when `ownerUserId == p.user_id`. In non-prod, ops may also drive `simulated: true` vehicles.
  - `async def audit_view(db, p: Principal, kind: str, ids: list[str]) -> None`, which writes `{_id, userId, role, kind, ids, at}` to the `audit` collection.

The table to write into `access.py` and copy into CONTRACT.md. Phase 2 routes are included so the matrix covers them:

| Rule | Routes |
|---|---|
| public | `GET /health` |
| ANY | `GET /hazards`, `GET /hazards/fire`, `GET /zones`, `GET /me`, `POST /me/join`, `WS /live` |
| OPS | `GET /households`, `POST /households`, `GET /calls`, `GET /calls/{call_id}`, `POST /calls/dial`, `POST /plans/solve`, `GET /plans/latest`, `GET /requests/open`, `POST /requests/{request_id}/escalate`, `POST /requests/{request_id}/close`, `POST /roads/closures`, `GET /vehicles`, `POST /assignments/{assignment_id}/approve`, `POST /assignments/{assignment_id}/cancel`, `GET /drivers/applications`, `POST /drivers/applications/{app_id}/approve`, `POST /drivers/applications/{app_id}/reject`, `GET /ops/control`, `POST /ops/control`, every `/sim/*` (non-prod only) |
| `{admin}` | `POST /admin/invites`, `GET /admin/members` |
| `{driver}` + OPS (owner check) | `GET /vehicles/{vehicle_id}/run`, `POST /assignments/{assignment_id}/accept`, `POST /assignments/{assignment_id}/decline`, `POST /assignments/{assignment_id}/progress` |
| `{driver}` (owner check; ops only on simulated vehicles, non-prod) | `POST /vehicles/{vehicle_id}/presence`, `POST /vehicles/{vehicle_id}/position`, `POST /vehicles/{vehicle_id}/safety` |
| `{driver}` + OPS | `POST /hazards/photo` |
| `{resident, driver}` | `GET /me/household`, `PUT /me/household`, `POST /me/driver-application`, `GET /me/driver-application` |
| internal | `/agent/*`, `/persona/*`, `PATCH /households/{household_id}/record` |
| internal_or_ops | `POST /zones/{zone_id}/status` |

- [ ] **Step 1: Write the failing tests:**
  - `test_every_route_is_in_the_table`: for every `app.routes` entry, including the WebSocket, `(method, path)` is in `ACCESS`, and `ACCESS` has no stale keys.
  - `test_access_matrix`, parametrized over each `(route, caller)`, where caller is one of: no token, each of the four roles, no role, internal token. It expects:
    - 401 with no credentials on any non-public route;
    - 403 for a role not in the rule;
    - for an allowed role, neither 401 nor 403. Path params use IDs seeded by a fixture that makes one vehicle owned by `user_driver`.
  - `test_contract_lists_every_rule`: each table row's path appears in the CONTRACT.md "Access" section.
  - `test_driver_cannot_touch_another_vehicle`: 403 on `/vehicles/{other}/position` and on `/assignments/{other}/accept`, plus one `audit` doc with `kind: "denied"`.
  - `test_ops_view_of_households_is_audited`
  - `test_vehicles_volunteer_is_gone` (404 or 405).
- [ ] **Step 2: Run** `uv run --project api pytest api/tests/test_access.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `enforce_access` reads `request.scope["route"].path`, looks up the rule and calls the Task 2 dependencies.
  - Register it with `FastAPI(dependencies=[Depends(enforce_access)])`.
  - Add the owner checks and `audit_view` calls in the handlers named above.
- [ ] **Step 4: Run** the full suite: `scripts/verify.sh api`, then `scripts/verify.sh api --real-db` (this touches assignments and dispatch). Expected: all PASS.
- [ ] **Step 5: Commit:** `feat(api): one route-by-role table, enforced on every route; close the S4 open writes`.

### Task 4: Accounts API (membership, admins, residents, driver applications, invites, the ops switch)

**Files:**
- Create:
  - `api/core/workos.py`: a thin httpx client.
  - `api/routes/me.py`, `api/routes/drivers.py`, `api/routes/admin.py`, `api/routes/ops.py`
  - `api/core/ratelimit.py`
- Modify:
  - `api/main.py` (routers)
  - `api/routes/households.py` (`POST /households` for phone registration)
  - `api/agent/dialer.py` (consent check)
  - `docs/CONTRACT.md` (new endpoints and fields: `households.ownerUserId`, `households.consent`, `vehicles.ownerUserId`, `driverApplications`)
- Test: `api/tests/test_accounts.py`, using a `FakeWorkOS` fixture with in-memory users, memberships and invitations.

**Interfaces:**
- Consumes: `Principal`, `ACCESS` (Task 3), `real_calls_on` (existing).
- Produces:
  - `class WorkOS`, with methods:
    - `get_user(user_id) -> {"id","email","email_verified","first_name","last_name"}`
    - `find_membership(user_id) -> dict | None`
    - `create_membership(user_id, role) -> dict`
    - `set_role(membership_id, role) -> dict`
    - `invite(email, role) -> dict`
    - `list_members() -> list[dict]`
  - REST paths, which Step 0 confirms: `GET /user_management/users/{id}`; `GET`/`POST /user_management/organization_memberships`; `PUT /user_management/organization_memberships/{id}`; `POST /user_management/invitations`.
  - `get_workos()`, a dependency that tests override.
  - `POST /me/join` → `{role, organizationId}`. It is idempotent: it creates the membership if missing and promotes the user to `admin` when `email_verified` is true and the email is in `ADMIN_EMAILS`. It never demotes.
  - `GET /me` → `{userId, email, role, household: bool, driverApplication: "pending"|"approved"|"rejected"|null}`.
  - `GET`/`PUT /me/household`. The body is `{address, lon, lat, people: int, mobility: [...], phone, consent: {calls: bool, texts: bool}}`, using the existing mobility values from CONTRACT. The server stamps `consent.at`, `consent.textVersion`, `consent.source: "self"`, `simulated: false` and `ownerUserId`. One household per user.
  - `POST /households` (ops). Same body plus `name`; `consent.source: "operator"`, and `consent.calls` must be true (verbal consent recorded).
  - `POST /me/driver-application`, with body `{name, phone, seats: 1–8, wheelchair: bool, address, lon, lat, consent}`.
  - `POST /drivers/applications/{id}/approve`. It creates a vehicle `{simulated: false, ownerUserId, seats, wheelchairSpaces, location}`, calls `set_role(..., "driver")` and sets the application to `approved`.
  - `POST /admin/invites`, with body `{email, role: "operator"|"admin"}`.
  - `GET`/`POST /ops/control` with `{realCalls?: bool, fireZones?: bool}`. It writes the same `simControl.standIns` keys the dialer and zones already read.
  - `ratelimit.check(key: str, limit: int, per_s: int)`, which raises 429. Applied per user: `/me/join` 10/min, `PUT /me/household` 20/h, `POST /me/driver-application` 5/h.

- [ ] **Step 0: Confirm the WorkOS details** against https://workos.com/docs/reference/authkit (users, organization memberships, invitations): exact paths, field names and the role field (`role_slug`). Fix the Interfaces above if they differ, before writing tests.
- [ ] **Step 1: Write the failing tests:**
  - `test_join_creates_resident_membership`
  - `test_join_is_idempotent`
  - `test_admin_email_verified_becomes_admin`
  - `test_admin_email_unverified_stays_resident`
  - `test_admin_email_match_is_case_insensitive`
  - `test_household_put_stamps_consent_and_owner`
  - `test_resident_sees_only_own_household`
  - `test_household_rejects_non_us_phone` (same rule as the old volunteer route)
  - `test_driver_application_then_approve_creates_owned_vehicle_and_sets_role`
  - `test_reject_leaves_role`
  - `test_invite_operator`
  - `test_dialer_skips_real_household_without_call_consent`
  - `test_dialer_still_calls_simulated_homes`
  - `test_ops_control_turns_real_calls_off_and_on`
  - `test_join_rate_limited`
- [ ] **Step 2: Run** `uv run --project api pytest api/tests/test_accounts.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** to the interfaces. `dialer.due()` adds `{"$or": [{"simulated": True}, {"consent.calls": True}]}`.
- [ ] **Step 4: Run** `scripts/verify.sh api` and `scripts/verify.sh api --real-db`. Expected: PASS.
- [ ] **Step 5: Commit:** `feat(api): accounts, driver applications, invites, consent-gated calls, ops switch`.

### Task 5: `/agent/*` resolves the household on the server only (S10)

**Files:**
- Modify: `api/routes/agent.py:33-70`, `docs/CONTRACT.md` (`/agent/*` rows)
- Test: `api/tests/test_agent.py`

**Interfaces:**
- Produces: `/agent/start` takes `householdId` and `callId` only from the call record matching `cartesiaCallId`. The body fallback works only when `env in ("dev","test")`, otherwise 404. `/agent/turn` refuses (409) a `callId`/`householdId` pair that no started call holds.

- [ ] **Step 1: Write the failing tests:**
  - `test_start_ignores_body_household_in_prod`
  - `test_turn_rejects_mismatched_pair`
  - `test_start_resolves_from_cartesia_call_id`
- [ ] **Step 2: Run** `uv run --project api pytest api/tests/test_agent.py -q`. Expected: the first two FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `scripts/verify.sh api`, then `uv run --project api python evals/run.py`. Expected: PASS, and the evals print the same numbers as `phase-1-report.md`.
- [ ] **Step 5: Commit:** `fix(agent): the server picks the household; no body fallback outside dev (S10)`.

### Task 6: `/live` signs in and filters by role

**Files:**
- Modify: `api/live.py`, `docs/CONTRACT.md` (§live events: the auth message and who sees which event)
- Test: `api/tests/test_live_auth.py`

**Interfaces:**
- Consumes: `verify_token`, `Principal` (Task 2).
- Produces:
  - The client's first frame, within 5 s, is `{"type":"auth","token":"..."}`. The server replies `{"type":"ready","role":...}`.
  - It closes with code **4401** for a missing, invalid or expired token (also on expiry mid-stream), and **4403** for no role.
  - `LiveHub` keeps `(ws, Principal, owned: set[str])`, where `owned` holds the user's vehicle and household IDs, refreshed on `vehicle.updated` and `household.updated` for that user.
  - `def visible(p: Principal, owned: set[str], type_: str, data: dict) -> bool`. Rules:
    - OPS see everything.
    - Everyone sees `zone.updated` and `hazard.updated`.
    - A driver sees `vehicle.*` for owned vehicles, and `assignment.updated` and `request.updated` for assignments on owned vehicles.
    - A resident sees `household.updated` and `request.updated` for their own household.
    - Nobody but OPS sees `call.*` or `plan.updated`.
  - `broadcast` sends each socket only what `visible` allows.

- [ ] **Step 1: Write the failing tests:**
  - `test_live_closes_4401_without_auth`
  - `test_live_closes_4401_on_bad_token`
  - `test_live_closes_when_token_expires` (token with `exp` 1 s ahead)
  - `test_visible_matrix`, a table test over role × event type × owned or not.
  - `test_resident_never_receives_other_household`
- [ ] **Step 2: Run** `uv run --project api pytest api/tests/test_live_auth.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `scripts/verify.sh api --real-db` (change streams). Expected: PASS.
- [ ] **Step 5: Commit:** `feat(live): sign in with the first message; each role gets only its events`.

### Task 7: Web sign-in, sessions and the token on every API call

Load `frontend-design:frontend-design` first. Read `workos-authkit-nextjs.md` and `workos-authkit-setup.md` from the workos skill, and the authkit-nextjs README.

**Files:**
- Create:
  - `web/middleware.ts` (Next 15)
  - `web/app/login/route.ts`, `web/app/signup/route.ts`, `web/app/callback/route.ts`, `web/app/welcome/route.ts`
  - `web/app/auth/actions.ts` (`signOutAction`, a POST server action)
  - `web/lib/auth.ts`
  - `web/components/AccountMenu.tsx`
- Modify:
  - `web/app/layout.tsx` (`AuthKitProvider`)
  - `web/lib/api.ts` (bearer and retry)
  - `web/lib/live.ts` (auth frame and reconnect)
  - `web/lib/env.ts` (unchanged API)
  - `web/package.json`
  - `web/app/console/page.tsx`, `web/app/calls/page.tsx`, `web/app/driver/page.tsx`, `web/app/driver/fleet/page.tsx` (role guards)
  - `web/e2e/prod-hides-sim.spec.ts`: keep only the landing-page test; the console tests need a session and move to `roles.spec.ts` (Task 9)
  - `web/playwright.config.ts`: add a `setup` project and a `roles` project that depends on it. Both run only when the `E2E_*` variables are set; otherwise they skip with a printed reason.
  - `web/.gitignore` (`e2e/.auth/`)
- Create (tests): `web/e2e/roles.setup.ts`. It signs in each staging test user through the hosted AuthKit page and saves `storageState` to `web/e2e/.auth/<role>.json`.
- Test: `web/e2e/auth-redirects.spec.ts`

**Interfaces:**
- Consumes: `POST /me/join` → `{role, organizationId}` (Task 4); `/live` auth frame (Task 6).
- Produces:
  - `middleware.ts`: `authkitMiddleware({ middlewareAuth: { enabled: true, unauthenticatedPaths: ["/", "/about", "/login", "/signup", "/callback", "/demo"] } })`. The matcher excludes `_next`, static files and `maplibre-gl-worker.mjs`.
  - `/login` → `redirect(await getSignInUrl())`.
  - `/signup?as=resident|driver` sets an httpOnly cookie `wo_signup_as` (30 min, SameSite Lax), then `redirect(await getSignUpUrl())`.
  - `/callback` → `handleAuth({ returnPathname: "/welcome" })`.
  - `/welcome` (GET route handler) does four things:
    1. calls `POST /me/join` with the server-side `accessToken`;
    2. calls `refreshSession({ organizationId })`;
    3. clears `wo_signup_as`;
    4. redirects by role. `admin` goes to `/admin`, `operator` to `/console` and `driver` to `/driver`. A `resident` goes to `/me` when there is no driver intent, and to `/me/drive` when `wo_signup_as=driver`.
  - `lib/auth.ts`: `requireRole(...roles: Role[])`, a server helper that calls `withAuth({ ensureSignedIn: true })`. On a wrong role it redirects to that role's landing page, never to a 403 page. Also `landingFor(role)`.
  - `lib/api.ts`: `setTokenSource(fn: () => Promise<string | undefined>)`. Every request sends `Authorization: Bearer`. On a 401 it refreshes once and retries once.
  - `components/ApiAuth.tsx` (client): `useAccessToken()` feeds `setTokenSource`.
  - `lib/live.ts`: it sends the auth frame on open. On close 4401 it reconnects with a fresh token after 1 s; other closes use the existing backoff.

- [ ] **Step 1: Write the failing spec** `auth-redirects.spec.ts` (no WorkOS needed):
  - signed out, `/console`, `/calls`, `/driver`, `/me` and `/admin` each end on a URL starting with WorkOS's AuthKit host or `/login`;
  - `/`, `/about` and `/health` asset requests stay public;
  - `/signup?as=driver` sets the `wo_signup_as` cookie.
- [ ] **Step 2: Run** `cd web && pnpm test:e2e`. Expected: FAIL.
- [ ] **Step 3: Install and implement.** Install `@workos-inc/authkit-nextjs @workos-inc/node` and implement the interfaces.
- [ ] **Step 4: Run the checks.**
  - `pnpm lint && pnpm typecheck && pnpm build && pnpm test:e2e`. Expected: PASS.
  - The skill's checks: `rg -n "getSignInUrl\(" app` shows hits only in route handlers, and no GET sign-out route exists.
  - **Manual, against staging:**
    1. sign up as a resident and land on `/me`;
    2. sign out and land on `/`;
    3. open `http://localhost:3000/login` directly and finish without a PKCE error.
- [ ] **Step 5: Commit:** `feat(web): AuthKit sign-in, role landing, bearer token on API and /live`.

### Task 8: The new signed-in screens: `/me`, `/me/drive`, `/admin`, driver approvals

Load `frontend-design:frontend-design`. Afterwards run `design:ux-copy` on all wording and `design:accessibility-review` on all four screens.

**Files:**
- Create:
  - `web/app/me/page.tsx`, `web/app/me/HouseholdForm.tsx`, `web/app/me/drive/page.tsx`
  - `web/app/admin/page.tsx`
  - `web/app/console/drivers/page.tsx`
  - `web/components/AddressSearch.tsx`, restored with `git show 59f4167^:web/app/try/AddressSearch.tsx` and trimmed to `{onPick(address, lon, lat)}`
  - `web/components/ConsentFields.tsx`
- Modify:
  - `web/lib/api.ts` (typed clients for the Task 4 endpoints)
  - `web/app/console/Console.tsx`: a "Driver applications (n)" link, plus the `realCalls` and `fireZones` toggles via `/ops/control` for everyone with ops (they were sim-only).
- Test: `web/e2e/screens.spec.ts`, in the `roles` project (signed-in `storageState` from Task 7's setup, with the API mocked by `page.route`).

**Interfaces:**
- Consumes: the Task 4 endpoints, `requireRole` (Task 7).
- Produces:
  - `/me` (resident and driver). One primary action:
    - "Save my household" when no household exists;
    - otherwise the live status from `/live` `household.updated` and `request.updated`, shown with text and an icon, never color alone.
    - Fields: address, people, mobility needs, phone, call and text consent. The consent text is fixed and stored as `textVersion: "2026-12-v1"`.
    - Approved drivers see "You're approved to drive. Open the driver page" (48 px button).
  - `/me/drive`: the driver application form, with primary action "Apply to drive". Afterwards it shows the application status.
  - `/admin`: invite an operator or admin by email (primary action), list members, and link to `/console`, `/console/drivers` and `/calls`.
  - `/console/drivers`: pending applications, each with Approve and Reject.

- [ ] **Step 1: Write the failing spec.** It asserts at 390 px and 1440 px:
  - each screen's primary button is visible;
  - tap targets are at least 48 px on `/me` and `/me/drive`;
  - saving the household sends `consent.calls`;
  - approving an application calls `/drivers/applications/{id}/approve`;
  - there is no horizontal overflow and no console errors.
- [ ] **Step 2: Run** it. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pnpm lint && pnpm typecheck && pnpm build && pnpm test:e2e`. Expected: PASS. Then take screenshots of all four screens at 390 px and 1440 px into `.playwright-mcp/phase-2/`, and fix overlap, overflow and contrast.
- [ ] **Step 5: Commit:** `feat(web): resident, driver-application, admin and approvals screens`.

### Task 9: Real sign-in per role, settings and docs

**Files:**
- Create: `web/e2e/roles.spec.ts`
- Modify:
  - `.github/workflows/ci.yml`: the roles project on pushes to `main` and same-repo PRs only, never on forks.
  - `.env.example`, `web/.env.local.example` (create): names only.
  - `render.yaml` (`sync: false` for `WORKOS_API_KEY`, `WORKOS_CLIENT_ID`, `WORKOS_ORGANIZATION_ID`, `ADMIN_EMAILS`)
  - `docs/MIGRATION.md` §2 (a WorkOS account entry) and §3 (where each variable lives)
  - `docs/ARCHITECTURE.md` (auth flow), `docs/CONTRACT.md` (auth paragraph), `docs/PRODUCT-CLEANUP.md` (tick Phase 2 items), `docs/AUDIT.md` (S4, S10 and S11 closed)

**Interfaces:**
- Consumes: the staging test users and the GitHub secrets `E2E_ADMIN_EMAIL`, `E2E_OPERATOR_EMAIL`, `E2E_DRIVER_EMAIL`, `E2E_RESIDENT_EMAIL`, `E2E_PASSWORD`, plus `WORKOS_*` for staging. Prem sets them up (see the setup list).

- [ ] **Step 1: Write** `roles.spec.ts`. For each role:
  - signing in lands on the right page;
  - one forbidden page redirects to the role's own landing page;
  - one forbidden API call returns 403.

  Then move the operator console assertions from `prod-hides-sim.spec.ts` here.
- [ ] **Step 2: Run** `pnpm exec playwright test --project roles` locally with the staging users. Expected: the new specs FAIL until Steps 3 and 4 are done, then PASS.
- [ ] **Step 3: Update the settings and docs** listed above.
- [ ] **Step 4: Run** `scripts/verify.sh all`, `scripts/verify.sh api --real-db` and `pnpm test:e2e`. Expected: all PASS.
- [ ] **Step 5: Commit:** `test(web): sign-in per role against WorkOS staging; settings and docs`.

### Before the PR

- [ ] `verify`, then `/code-review` at **high** (auth), then `/security-review` (auth and routes), then `superpowers:verification-before-completion`.
- [ ] Ask Prem. Then push `feat/auth-roles` and open the PR, which lists:
  - the contract changes;
  - the two dependencies with their one-line reasons;
  - the new `WORKOS_ORGANIZATION_ID`;
  - the GitHub secrets.

  Wait for CI. Prem merges.

## Not in this phase

- Google Places addresses (Phase 3).
- `/demo` and the live demo workspace (Phase 4).
- Full admin console, member removal and role editing UI beyond invites (Phase 5).
- Text messages: consent is collected now, and nothing sends texts yet.
- Deleting location history on a schedule (Phase 4 adds live locations; the TTL comes with them).
- A person holding two roles. A resident who is approved to drive becomes `driver` and keeps their household through `/me`.
