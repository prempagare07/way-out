# Prompt 5: from prototype to a working product

Paste into Claude Code from the repo root:
`Read docs/prompts/full-product.md and carry it out, one phase at a time.`

---

You are taking Way Out from a hackathon prototype to a working product for one owner, Prem. Read CLAUDE.md, AGENTS.md, docs/ARCHITECTURE.md, docs/CONTRACT.md, docs/PRODUCT-CLEANUP.md, docs/AUDIT.md and docs/MIGRATION.md first.

## Where things stand (checked Dec 10, 2026)

- **Nothing is on GitHub yet.** `origin/main` is the empty first commit. Local `main` has the code import, and 10 commits sit on a straight stack of local branches with `refactor/dedupe` on top: Render setup, audit fixes S1/S2/S5/S8, dead code, dedupe. Nothing is deployed.
- **No login.** The only lock is the shared `INTERNAL_TOKEN`. Every operator, driver and admin action is open, and the sim routes are registered in every environment.
- **Hackathon code is still in:** `/results`, `/system`, `/drill`, `/report`, `/try`, the TechMarquee, zonewatch/TinyFish, Tiger Data, sim compare, and the Gemini/Bedrock settings. See PRODUCT-CLEANUP Phases 1–2.
- **Maps today:**
  - MapLibre with free OpenFreeMap tiles and deck.gl layers (homes, vehicles, routes, the fire ring, the evacuation replay);
  - Photon for address search.
  - Simulated homes get generated grid addresses, not real ones.
  - Drivers already send GPS from the driver page.
- **Local settings are ready:** `.env` (API) and `web/.env.local` (web), both gitignored. They already name every new variable this build uses. Use exactly these names, and never print their values:
  - Login: `WORKOS_API_KEY`, `WORKOS_CLIENT_ID`, `WORKOS_COOKIE_PASSWORD`, `NEXT_PUBLIC_WORKOS_REDIRECT_URI`, `ADMIN_EMAILS`
  - Observability: `LOGFIRE_TOKEN`, `SENTRY_DSN`, `NEXT_PUBLIC_SENTRY_DSN`
  - Google Maps: `NEXT_PUBLIC_GOOGLE_MAPS_API_KEY`, `NEXT_PUBLIC_GOOGLE_MAP_ID`, `GOOGLE_MAPS_API_KEY`
  - Demo: `DEMO_DB_NAME`

## Ground rules

- **One phase per branch and PR.** Order: plan → Prem approves the plan → build with tests first → checks → PR → wait for Prem.
- **Ask Prem before every push, merge, deploy, branch deletion, or change to a live service.**
- **Budget:** free tiers first, under $20 a month in total (docs/MIGRATION.md). No new paid service without asking. Google Maps must stay inside its free monthly caps (Phase 3).
- **The users are often older or disabled.** Every screen meets WCAG 2.2 AA:
  - at least 16 px body text;
  - 48 px tap targets on driver and resident screens;
  - full keyboard use;
  - nothing conveyed by color alone.
- **Keep the honesty rules in AGENTS.md.** Never promise a ride or a time the system doesn't have.
- **Simulated data is never mixed with real data, and always labeled.**
- **People's locations are sensitive:**
  - collect only what the feature needs;
  - show only to the roles that need it;
  - audit every view;
  - delete on a schedule.
- **Dependencies:** no new UI kit, chart library or auth library beyond what this file names without asking. Prefer the existing components (`web/components/ui.tsx`), Tailwind and plain SVG charts (like the current results page).

## Skills and plugins to use

Check `/plugin` first. If a plugin below is missing, give Prem the install command and wait.

| When | Use |
|---|---|
| Before designing any phase | `superpowers:brainstorming`, then `superpowers:writing-plans` (save to `docs/plans/<phase>.md`) |
| Building | `superpowers:test-driven-development`, plus `superpowers:subagent-driven-development` for independent tasks; `feature-dev` for the auth, maps, demo and admin features |
| Bugs | `superpowers:systematic-debugging` |
| **Every UI change (the main UI skill)** | `frontend-design:frontend-design` for direction and build |
| UI review | `design:accessibility-review` (WCAG audit), `design:ux-copy` (all wording), `design:design-critique` (before the PR) |
| Seeing the UI | `playwright`: screenshots at 390 px and 1440 px, end-to-end tests per role |
| Login | the `workos` plugin's AuthKit + RBAC skills |
| Maps | `context7` for the Google Maps JavaScript API, `@vis.gl/react-google-maps`, `@deck.gl/google-maps` and the Places API (New); WebFetch for Google's current pricing and Service Specific Terms |
| Observability | the `logfire` plugin (FastAPI instrumentation), the `sentry` plugin |
| Library docs | `context7` (Next.js 15, FastAPI, WorkOS, Logfire, MapLibre) |
| Checks and reviews | `verify` on every commit. `/code-review` once per PR at medium effort (high only for auth, dispatch, admin). `/security-review` only when a PR touches auth, API routes or user input. `/simplify` weekly, not per PR |
| Before claiming done | `superpowers:verification-before-completion` |
| Last phase | `claude-security` on the whole repo |
| Shipping | the `release` skill; `render`, `vercel` and `github` for deploys and CI |

Use the `mongodb` MCP only against the local database.

## Phase 0: get the finished work onto GitHub (`main`)

1. Confirm the branch stack is linear (each branch is an ancestor of `refactor/dedupe`). Then fast-forward `main` to `refactor/dedupe`. Use `git branch -f main refactor/dedupe` and then check out `main`, so local files don't block the switch.
2. Run `verify` on `main`.
3. **Ask Prem**, then push `main`. Watch CI until it's green.
4. Ask before deleting the merged local branches.
5. Ask Prem whether Render and Vercel are set up (MIGRATION §4). If not, walk him through them now, one step at a time, checking each.

## Phase 1: remove the hackathon code (`chore/remove-hackathon`, `chore/gate-sim`)

Do PRODUCT-CLEANUP Phases 1 and 2:

- Remove the pages, modules and settings in its table.
- Rewrite the hackathon wording.
- **Keep the simulation engine** (`api/sim/*`, stand-ins, the evacuation replay). It becomes the demo workspace in Phase 4. For now, load its routes only when `ENV != prod`.
- Remove the old `/try` kiosk. It wrote into the backend, and AUDIT S3 found it could take over a real household. Phase 2's sign-up replaces it for real users, and Phase 4's browser-only "Try it with your address" replaces it for visitors.
- Keep the 99% mobility test and the evals green.
- Update ARCHITECTURE, CONTRACT and `.env.example`.

## Phase 2: accounts, login and roles (`feat/auth-roles`)

**Provider.** WorkOS AuthKit: free up to 1M monthly active users, with roles, MFA and magic-link sign-in included. Confirm this choice in brainstorming against a self-hosted option. If self-hosted wins, explain why and ask first.

**Roles:**

| Role | Who | Lands on | Can do |
|---|---|---|---|
| `admin` | Prem; any email in `ADMIN_EMAILS` gets it on first sign-in | `/admin` | everything, plus the admin console and the live demo workspace |
| `operator` | dispatchers, invited by an admin only | `/console` | calls, approvals, plans, roads, zones, the live map |
| `driver` | volunteers who sign up, then are approved by an operator or admin | `/driver` | their own vehicle and assignments |
| `resident` | people who register their household | `/me` | their own household: address, people, mobility needs, phone, consent, live status |

There is no stakeholder login. Anyone can watch the public demo at `/demo` without signing in (Phase 4).

**Web:**

- AuthKit with Next.js middleware, at `/login`, `/signup` (resident or volunteer driver) and `/callback`.
- Signed-out visitors to protected pages go to `/login`; signed-in users land on their role's page.
- Sign-up asks for explicit consent to automated calls and texts, and stores it with a timestamp.
- Residents without email can be registered by an operator over the phone, as today.

**API:**

- A FastAPI dependency checks WorkOS access tokens against WorkOS's JWKS, using `WORKOS_CLIENT_ID`. It provides `current_user` and `require_role(...)`.
- Write a route → role table into CONTRACT.md, then enforce it.
- The internal token stays only for the voice agent and server-to-server calls.
- `/live` authenticates too, and sends each role only the events it may see.
- Close AUDIT S3, S4, S10 and S11 and `/requests/{id}/close|escalate`.
- Rate-limit the public endpoints: kiosk, sign-up, volunteer.
- In prod, refuse to start with the default `INTERNAL_TOKEN` or `CORS_ORIGINS=*`.

**Tests:**

- A 401/403 matrix for every route.
- A Playwright sign-in test per role, using WorkOS staging test users.

**Settings:** add the WorkOS variables to `.env.example`, `render.yaml` (`sync: false`), Vercel and MIGRATION §3.

**Tell Prem exactly what to set up in WorkOS:**

- a staging environment;
- the redirect URIs `http://localhost:3000/callback` and the prod URL;
- the four roles;
- where the API key and client ID go.

## Phase 3: Google Maps and real addresses (`feat/google-maps`)

**Base map:**

- Use the Google Maps JavaScript API vector map (with a Map ID) through `@vis.gl/react-google-maps`.
- Keep every existing deck.gl layer through `GoogleMapsOverlay` (`@deck.gl/google-maps`): homes, vehicles, routes, the fire ring, the replay and the legend.
- Put it behind one map component, so pages don't care which map is underneath.
- When `NEXT_PUBLIC_GOOGLE_MAPS_API_KEY` is empty, or Google fails to load, fall back automatically to today's MapLibre + OpenFreeMap map.

**Real addresses** (resident sign-up, an operator registering a household, a driver's home base):

1. Google Places Autocomplete (New), with session tokens.
2. Then a "Confirm your home on the map" step: the person drags the pin to their actual door or driveway.
3. Store the address text and pin as the person confirmed them, plus Google's `place_id`.

**Google's terms:**

- Before storing anything that came from Google, read Google Maps Platform's current Service Specific Terms on caching Places and Geocoding content, and follow them.
- Write into ARCHITECTURE.md what is stored and why it's allowed.
- If the terms don't allow keeping Google-derived coordinates, keep only the person-confirmed pin and `place_id`. Use the free US Census geocoder for any server-side geocoding (bulk imports, phone registrations).

**Driver navigation:**

- Keep the free "Open in Google Maps" links for turn-by-turn directions.
- Road ETAs on the console with the Routes API (Compute Routes Essentials) are optional: behind a setting, with a daily cap.

**Cost guard:**

- Google needs a billing account. Each Essentials service gets 10,000 free calls a month; stay inside that.
- Tell Prem to set daily quotas per API in Google Cloud:
  - Dynamic Maps 300 a day;
  - Autocomplete 300 a day;
  - Geocoding 100 a day;
  - Routes 100 a day.
- Add a $1 budget alert.
- Restrict the browser key to the app's domains (localhost, the Vercel URL) and to Maps JavaScript + Places.
- Restrict the server key (`GOOGLE_MAPS_API_KEY`) to Geocoding and Routes only.

**Tests:**

- The map renders with and without a key (fallback works).
- An end-to-end address flow with a mocked Places response.
- No real Google calls in unit tests or CI.

## Phase 4: demo workspace and live locations (`feat/demo-workspace`, `feat/live-locations`)

There are two demos: a public one anyone can watch, and a live one Prem runs.

**The public demo** (`/demo`, no login, linked from a home-page button: "Watch a simulated evacuation"):

- **It's a recording, not a live run.** The public page never calls the API or the database: it plays a pre-recorded replay entirely in the browser. That way:
  - it works while Render Free is asleep;
  - visitors can't load the server or the free Atlas cluster;
  - it can't be abused.
- **Making the recordings.**
  - `scripts/export_demo.py` runs a scenario locally and writes a compact replay file to `web/public/demo/<scenario>.json`, served free from Vercel.
  - Keep each file small (target under 2 MB gzipped): fewer frames, rounded coordinates, and about 1,500 homes for the big scenario if needed.
  - The admin can re-export from the demo workspace.
- **The map.** Use the free OpenFreeMap map, not Google, so public traffic never spends Google's 10,000 free monthly map loads.
- **The experience: a guided walkthrough.**
  - Play, pause, speed and a scenario picker.
  - Short captions at key moments ("Every household gets a call", "Wheelchair and stretcher riders are picked up first", "The fire reaches this street; everyone here is already out").
  - It ends with the results and two buttons: Register your household, Volunteer to drive.
- **A second mode: "Try it with your address."** The visitor types an address (the free Photon search, as today) or taps the map, then answers the same questions the phone agent asks:
  - Who's home?
  - Does anyone use a wheelchair, or need a stretcher?
  - Do you have a car you can drive?

  They watch a simulated fire and evacuation play out around that spot: the call, their place in the pickup order and why, a simulated driver arriving, the drive to the nearest safe shelter.
  - **It runs entirely in the browser:** a scripted, illustrative timeline generated from their answers and a synthetic neighborhood around the point. It's not the real dispatcher, and it says so.
  - **Nothing is saved or sent to Way Out's servers.** Say plainly that the address goes only to the map search service to find it.
  - It ends with: Register your household for real.
- **Clearly simulated.** A permanent "Simulated: not a real fire" label, fictional households, and nothing that looks like a real alert.
- **Works on phones.** It's accessible (captions readable by screen readers, the controls usable by keyboard) and respects reduced-motion settings.

**The live demo workspace** is for Prem to run scenarios live, for example on a stakeholder call:

- **Separate data:** its own database, `DEMO_DB_NAME` (default `wayout_demo`), on the same cluster.
  - Only admins can switch to it.
  - Real and demo data can never mix; enforce this at the database-access layer, with a test.
- **Always labeled:** every demo screen shows a fixed "SIMULATED DEMO" banner, and screenshots and exports carry it too.
- **Never contacts anyone:** it never dials a real phone or sends a text. Stand-in callers only, enforced in code, with a test.
- **Scenarios:**
  - The admin picks a scenario (pocket-fire about 200 homes, North Scottsdale about 6,000 homes) and a size.
  - Seeding runs in the background with a progress bar, within the free Atlas cluster's limits.
  - Synthetic households sit on real streets (snapped to real road segments or address ranges from OpenStreetMap or Census TIGER).
  - They get fictional names and block-level addresses ("7200 block E Pinnacle Peak Rd").
  - Never pair a real house number with a fictional disabled person.
- **Run controls:** start, pause, speed (1× to 60×) and reset. Precompute and store the evacuation replay when the scenario is seeded, so playback is instant even on Render Free.
- **Presenter mode:** a full-screen stakeholder view (map, 4 key numbers, the timeline) for screen sharing.

**Live locations** (real workspace):

- **Drivers:**
  - The driver page already streams GPS while it's open.
  - Add a Screen Wake Lock so the phone keeps sending, and show "location paused" when the browser stops it.
  - Operators and the admin see each driver live: last-seen age, heading, current assignment and a 15-minute trail.
- **Residents:**
  - By default only their registered home is shown.
  - Live location only with explicit opt-in during an active ride request ("Share my location until I'm picked up"), and only while the page is open.
  - It stops automatically at pickup or safe arrival, or after 6 hours, and is deleted 30 days after the incident.
  - Never shown to other residents.
- **Every view of a person's live location by an operator or admin writes an audit entry.**
- **Tell Prem plainly:** a web page can't send location in the background on phones. Continuous tracking with the screen off needs a native app later.

**Tests:**

- Demo/real isolation.
- No real dialing in demo.
- The public `/demo` page, in both modes, makes zero calls to Way Out's API (Playwright asserts no requests to the API host), and each replay file stays under its size budget.
- "Try it with your address" also works with a map tap alone, with no address search request.
- The location deletion job.
- Role checks on every location endpoint.

## Phase 5: the admin console (`feat/admin-console`)

`/admin` is for Prem only. Every number shows its time window and updates every 15 s (polling, or an admin-only `/live` channel). A switch at the top picks the real or demo workspace. Tabs:

1. **Live map:**
   - drivers (live), households (by mobility need), open requests, vehicles on trips, the fire, zones;
   - filter by role and state;
   - click any dot for details. Phone numbers stay hidden until an explicit reveal, which writes an audit entry.
2. **System health:**
   - API version and commit, environment and uptime;
   - whether the service is waking from Render Free sleep;
   - background-worker heartbeats;
   - MongoDB ping latency and storage used against the 512 MB free limit;
   - open live connections;
   - requests a minute, p50/p95 latency and the 5xx rate over 1 h and 24 h.
3. **Users:**
   - counts by role, active now (seen in the last 5 minutes), and new sign-ups over 7 and 30 days;
   - pending driver approvals (approve or reject);
   - invite an operator, change a role, disable an account, search.
4. **Product stats:**
   - registered households and people needing rides, by mobility need;
   - active zones and incidents, and requests by state;
   - rides completed, with time to pickup p50/p95;
   - calls placed, answered and failed, and the callback rate.
5. **Usage and cost:**
   - Claude calls, tokens and estimated dollars (from each response's usage and the Haiku 5.5 price in config);
   - Cartesia call minutes;
   - Google Maps calls per service against each 10,000 free monthly cap;
   - month-to-date total against the $20 budget.
6. **Audit and errors:**
   - the audit log (who did what, when; filterable);
   - recent errors, with links to Logfire and Sentry.

**Implementation:**

- A request-metrics middleware writes per-minute rollups to a MongoDB time-series collection that expires after 30 days, small enough for the free cluster.
- Workers write heartbeats.
- `GET /admin/*` endpoints are admin-only, and a test proves it.
- Logfire (`instrument_fastapi`, `pymongo`, `httpx`) and Sentry start only when their token or DSN is set; otherwise they do nothing.

## Phase 6: the public site (`feat/public-site`)

The home page tells real stories of people who died in wildfires because they couldn't get out, then shows how Way Out answers each failure.

**Research** (use WebSearch):

- Use well-documented US fires, for example the 2018 Camp Fire (Paradise, CA), the 2023 Maui fires (Lahaina), and the January 2025 Los Angeles fires (Eaton and Palisades).
- Focus on what official after-action reports, government data and major news found about evacuation: older adults, people with disabilities or without cars, failed warnings, and blocked roads.
- Use only facts you can cite. Add every source to `docs/sources.md` with the date you read it, and link "Sources" under each story.
- Present Prem with the draft facts and sources for approval before building the page.

**Tone:**

- Respectful and factual.
- No graphic detail, no photos of victims, no individual victims' names.
- Aggregate facts only.
- Every story ends with what Way Out does about it:
  - it calls every household;
  - mobility-first dispatch;
  - rides for people without cars;
  - honest status updates;
  - a live map for dispatchers.

**Page sections:**

- a hero with the mission and four actions: Register your household, Volunteer to drive, **Try the demo** (`/demo`: watch a simulated evacuation, or try it with your address), Sign in;
- the stories;
- how Way Out works, in 3–4 steps;
- one section each for residents, drivers and agencies;
- safety and privacy;
- FAQ;
- a footer with the "not an official emergency service; in danger, call 911" line.

Also rewrite `/about`.

**Build:**

- `frontend-design` sets the direction. Keep the map-first dark identity unless Prem approves something new.
- `design:ux-copy` writes the words: plain language, around a grade 6–8 reading level.
- `design:accessibility-review` checks the result.
- Largest Contentful Paint under 2.5 s on a mid-range phone.

## Phase 7: production basics and launch (`chore/prod-basics`)

- Sentry in the web app and the API.
- UptimeRobot monitors.
- Atlas backups on, and test a restore.
- Confirm the Google key restrictions and quotas are in place.
- CI runs:
  - the API tests against a real MongoDB (`MONGODB_TEST_URI`);
  - web lint, typecheck and build;
  - `pnpm audit` and `pip-audit` (non-blocking);
  - `knip`;
  - the Playwright role tests.
- Write `docs/TESTING.md`: how to run everything locally, plus a manual checklist per role and for a stakeholder demo.
- Run `claude-security` on the whole repo and fix High and Medium findings.
- Update README, ARCHITECTURE, CONTRACT and MIGRATION.
- Then, after Prem says yes: deploy, smoke-test prod, and recommend whether to move Render to Starter. A live demo on Free must start with the service already awake. The public `/demo` doesn't need the server at all.

## At the end of each phase

Report: what changed, the test results (actual output), screenshots of new screens at both widths, anything Prem must set up, and the next phase's plan. Then stop and wait.
