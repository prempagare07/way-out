# Migration: from the hackathon accounts to your own, on free tiers

The goal: everything runs on accounts you own, on free plans while you build, and **under $20 a month** once real people use it. Anthropic usage is paid from your API credits.

Prices and plan limits were checked in December 2026. Plans change, so confirm on each pricing page before you pay.

## 0. Before anything: commit the code

Right now `git ls-files` shows only `README.md`, so everything else in this folder is untracked. There are no `.env` files in the folder, so a commit is safe.

1. Add `.env.*` and `!.env.example` to `.gitignore`, so a future `web/.env.local` can't be committed by accident.
2. Run `git add -A && git commit -m "chore: import Way Out code"`, then push.

## 1. Target setup

| Piece | Where it runs | Plan | Cost |
|---|---|---|---|
| Web app (`web/`) | Vercel | Hobby | $0 |
| API + phone agent (one Docker service) | Render web service | Free while building; Starter once real people use it | $0, then $7/mo |
| Database (prod) | MongoDB Atlas | Free cluster (512 MB) | $0 |
| Database (dev) | Docker on your laptop (`infra/docker-compose.local.yml`) | n/a | $0 |
| Understanding callers | Anthropic API, Claude Haiku 5.5, with the rule interpreter as fallback | Your credits | about $0 |
| Phone calls and voice | Cartesia | Free for testing; Pro once real people call | $0, then $5/mo |
| CI (tests) | GitHub Actions. Render deploys itself on push to `main` | Free | $0 |
| Error tracking | Sentry | Developer (free) | $0 |
| Uptime alerts | UptimeRobot | Free | $0 |
| Sign-in and roles | WorkOS AuthKit (Staging + Production environments) | Free up to 1M monthly active users | $0 |
| Domain | Any registrar, or the free `*.onrender.com` and `*.vercel.app` URLs | Optional | $0, or about $10–15/yr |

Only two environments: **local dev** (your laptop) and **prod** (Render). Vercel preview deployments are the web app's only other stage: they get the WorkOS **Staging** values (§4) and sign in only from a URL registered in WorkOS Staging (§5). The old server setup is no longer used: Vultr, Caddy, SSH deploys, `api-dev`/`api-staging` and `vm-mongo` (see docs/PRODUCT-CLEANUP.md).

### What Render's free plan means for Way Out

- **It sleeps.** Render spins a free service down after 15 minutes without inbound requests and takes up to a minute to start again. While it's asleep or waking:
  - the console and driver pages hang;
  - the `/live` socket drops;
  - the background work inside the API stops: offer expiry, callbacks, the dialer's retry ladder and change streams.

  Fine for building and testing; **not acceptable once a real fire depends on it.**
- **A keep-alive ping is a stopgap.** An UptimeRobot check every 5 minutes keeps it awake. One service running all month (about 744 hours) fits in the 750 free hours. But Render staff have called this pattern abuse of the free tier, so use it for demos and testing only.
- **It's small and can restart at any time.** Free is 512 MB of RAM and a small CPU share. The disk is wiped on every redeploy, which is fine because the data lives in Atlas.
- **Starter ($7/mo)** has the same 512 MB, but 0.5 CPU, and it never sleeps. That's the production plan.

### Monthly budget

| Stage | What you pay | Total |
|---|---|---|
| Building and testing | nothing | **$0/mo** |
| Real people calling | Render Starter $7 + Cartesia Pro $5 + domain ≈ $1 | **≈ $13/mo** |
| Commercial (Vercel Hobby no longer allowed) | the above + the Next.js app as a second Render Starter service $7 | **≈ $20/mo** (about $19 without a custom domain) |

### What would push you over $20

- **Vercel Hobby is for personal, non-commercial use only.** Vercel Pro is $20 per user a month. The cheaper path is the second Render Starter service above.
- **Outgrowing 512 MB.** The next Render size, Standard, is $25/mo. Keep the 6,000-home simulations local; production only holds real households.
- **Outgrowing the free Atlas cluster.** Atlas Flex costs $8–30 for 30 days depending on load.
- **Cartesia:** the free plan doesn't allow commercial use. Pro is $5/mo and includes $5 of agent usage, about 110 call minutes at $0.03/min plus $0.014/min on a Cartesia number.
- **UptimeRobot's free plan is for hobby and non-profit projects.** Swap it once Way Out is commercial.

If you'd ever rather have a plain server, a Vultr 1–2 GB machine is $5–10/mo and never sleeps. The old `infra/` scripts did that.

## 2. Accounts to create, in order

Use one password manager entry per account. Turn on 2FA everywhere.

### 1. GitHub (the repo already exists: `prempagare07/way-out`)

- **Settings → Actions → General:** allow Actions. CI only runs the tests; no deploy secrets are needed.
- **Settings → Secrets and variables → Actions:** the WorkOS Staging secrets for the signed-in browser checks (the `roles` job in `ci.yml`; names in §3). Until they're all set the job skips and passes. Fork PRs never get them.
- **Settings → Billing:** set the Actions spending limit to $0. Public repos run Actions free; private repos get a monthly included allowance.

### 2. Render (free web service)

First, the code needs four changes. Prompt 1 in docs/CLAUDE-CODE.md does them:

- **A `render.yaml` Blueprint** for one Docker web service `wayout-api`:
  - `dockerfilePath: ./api/Dockerfile`, `dockerContext: .`
  - `healthCheckPath: /health`
  - `plan: free`, region `oregon`
  - `ENV=prod`; secrets marked `sync: false`
- **A Dockerfile that builds from the repo root.** Render's build settings are a Dockerfile path and a build context. The current Dockerfile uses a separate named context for `data/`, so it won't build there as is.
- **The API listens on `$PORT`** (Render sets it) and reads its version from `RENDER_GIT_COMMIT` when `GIT_SHA` isn't set.
- **The phone agent inside the API.** `voice/main.py` builds a Cartesia `VoiceAgentApp`, which is a plain FastAPI app (`.fastapi_app`). Mount it at `/voice` so one free service covers both. If Cartesia can't reach its websocket under a path prefix, make it a second Render service instead. Two always-on free services won't fit in 750 hours, so in that case go Starter.

Then:

1. Sign up at render.com with GitHub (Hobby workspace, $0). Give the Render GitHub app access to `prempagare07/way-out` only.
2. **New → Blueprint** → pick the repo. Render creates `wayout-api` from `render.yaml`.
3. **Environment:** fill in the secret values (§3). They stay in Render, never in `render.yaml`.
4. **Auto-deploy:** on push to `main`. Each deploy rebuilds the image.
5. **Connect → Outbound:** copy the outbound IP ranges for the Atlas allowlist (step 3).
6. Your API URL is `https://wayout-api.onrender.com`. With a domain, add `api.<domain>` under Settings → Custom Domains, as a CNAME to the onrender.com host; Render issues HTTPS.

### 3. MongoDB Atlas (free cluster)

1. Create a project `way-out`, then a **Free** cluster on AWS `us-west-2` (Oregon, next to the Render region).
2. **Database Access:** create a user `wayout-api` with readWrite on `wayout_prod` and a long random password.
3. **Network Access:** add the **Render outbound ranges** from step 2.5. Those ranges are shared with other Render customers, so the password still matters. Avoid `0.0.0.0/0`.
4. **Backups:** turn on free-cluster backups. Atlas takes a daily snapshot and keeps four.
5. **Connect → Drivers:** copy the `mongodb+srv://…` URI into Render as `MONGODB_URI`.
6. Know the limits:
   - 512 MB of storage, so keep the big simulations local.
   - Atlas may deactivate a free cluster that sits idle.
   - Change streams (which `/live` needs) work on the free cluster.

### 4. Vercel (Hobby)

1. Add New Project → import `prempagare07/way-out` → set **Root Directory** to `web`. Production branch: `main`.
2. Environment variables (Production): `NEXT_PUBLIC_API_URL` = your Render API URL, plus the WorkOS Production values `WORKOS_API_KEY`, `WORKOS_CLIENT_ID`, `WORKOS_COOKIE_PASSWORD` and `NEXT_PUBLIC_WORKOS_REDIRECT_URI` = `https://<web-url>/callback` (see "WorkOS" below and §3).
   **Preview (Prem's step):** the same four WorkOS names with the **Staging** values (a separate `WORKOS_COOKIE_PASSWORD`), never Production's. `NEXT_PUBLIC_WORKOS_REDIRECT_URI` = `https://<preview-url>/callback` for a preview URL you've added to WorkOS Staging's Redirect URIs (a branch's stable `…-git-<branch>-….vercel.app` alias); other previews show the public pages and fail at the hosted sign-in. The prod API checks tokens against the Production client ID, so a preview signed in with Staging gets `401` from it: previews are for the public pages and the sign-in flow, not live data.
   Without any WorkOS values (a preview before you set them), the landing pages still serve and every other page answers `503` "Sign-in isn't set up here." (`web/middleware.ts`), instead of failing on every route.
3. Copy the Vercel production URL into Render's `CORS_ORIGINS`.

### 5. WorkOS (sign-in and roles, free)

WorkOS gives every account two environments, **Staging** and **Production**. Staging is for your laptop and CI; Production is for the real app. Do these steps in **each** environment; only the URLs differ. Setup guide for this stack: [AuthKit with Next.js](https://workos.com/docs/authkit/nextjs).

1. Sign up at workos.com. Stay off the paid add-ons (custom domain, SSO connections).
2. **Sign-in methods:** enable email + password (the browser checks sign in with a password) and Magic Auth email codes (easier for older residents).
3. **Roles:** create exactly four, by slug: `admin`, `operator`, `driver`, `resident`, and make **`resident` the default role** (the one every new organization member gets). The API checks these slugs; no permissions are needed. See [Roles and Permissions](https://workos.com/docs/authkit/roles-and-permissions).
4. **Organization:** create one named **"Way Out"** ([Users and organizations](https://workos.com/docs/authkit/users-organizations)). Copy its ID (`org_…`) into `WORKOS_ORGANIZATION_ID`. Everyone who signs in is added to it by the API (`POST /me/join`) and starts as `resident`.
5. **Redirects** ([Configure a redirect URI, Initiate login URI](https://workos.com/docs/authkit/nextjs); [Sign-out URIs](https://workos.com/docs/authkit/sessions)):

   | Setting | Staging | Production |
   |---|---|---|
   | Redirect URI (`NEXT_PUBLIC_WORKOS_REDIRECT_URI`) | `http://localhost:3000/callback` | `https://<web-url>/callback` |
   | Initiate login URI | `http://localhost:3000/login` | `https://<web-url>/login` |
   | Sign-out URI (the default) | `http://localhost:3000/` | `https://<web-url>/` |

   Port 3000: the signed-in browser checks run there (`pnpm test:e2e:roles`). `<web-url>` is the Vercel production URL (or `app.<domain>`). A Vercel preview signs in against Staging only if you add its URL to the Staging column (Redirect, Initiate login and Sign-out); see §4. The mocked checks (`pnpm test:e2e`, port 3100) never reach WorkOS and need no registered URL.
6. **Secrets:** the environment's **API key** (`sk_…`) goes in `WORKOS_API_KEY` and its **Client ID** (`client_…`) in `WORKOS_CLIENT_ID` ("Set secrets" in [AuthKit with Next.js](https://workos.com/docs/authkit/nextjs)). Both go to the API (Render) and the web app (Vercel); see §3.
7. Generate `WORKOS_COOKIE_PASSWORD` for the web app: `openssl rand -base64 32` (one per environment, never shared between them).
8. **Admins:** put your own email in `ADMIN_EMAILS` on Render. When that email (verified) signs in, the API makes it `admin`. Admins invite operators from `/admin`; drivers apply from `/me/drive` and an operator approves them.
9. **Staging only, test users for the browser checks:** create four users with one shared password, add each to the Staging "Way Out" organization with one role each (`admin`, `operator`, `driver`, `resident`), and mark their emails verified. Use addresses you control (for example `you+wo-admin@…`), never real residents. Their emails and the password go in `web/.env.local` and the GitHub secrets (§3).

### 6. Anthropic Console (your credits)

1. Create a workspace or project `way-out` and an API key just for it. Set a **monthly spend limit**.
2. In Render's environment:
   ```
   ANTHROPIC_API_KEY=<key>
   CLAUDE_MODEL=claude-haiku-5-5
   ```
   Live calls use Claude when the key is set, and the free rule parser when it isn't or Claude fails (see `api/agent/interpreter.py`). Stand-ins and evals always use the rule parser. `CLAUDE_FALLBACK_MODEL` is the older name for `CLAUDE_MODEL` and still works; `ALLOW_PAID_MODELS` and `GEMINI_API_KEY` are no longer read.
3. Cost: Haiku 5.5 is $0.10 per million input tokens and $0.50 per million output tokens for prompts up to 100K tokens. One caller turn (about 2K tokens in, 200 out) costs about $0.0003, so 1,000 six-turn calls cost under $2.

### 7. Cartesia (voice and phone)

1. Create an account. Start on **Free**: 20K credits, $1 of agent usage, 1 phone number, testing only.
2. Copy the API key into `CARTESIA_API_KEY`.
3. Create an agent `wayout-prod` → `CARTESIA_AGENT_ID`.
4. Get a phone number → `CARTESIA_FROM_NUMBER_ID`.
5. **Self-host the agent.** Per `voice/README.md`, Cartesia stopped hosting Line SDK code on Dec 1, 2026. Point the agent at your service with `cartesia connect --url https://<api-url>/voice/<VOICE_KEY>` (or the second service's URL). The key is the agent's only lock: the Cartesia SDK's routes have no authentication.
6. **On Render Free, a call that starts while the service is asleep fails or goes silent.** Test with the service awake, and move to **Starter** before any real resident is called.
7. Before real residents call, upgrade Cartesia to **Pro ($5/mo)**: commercial use and 3 numbers.

### 8. Sentry (Developer, free)

- The free plan gives one user and 5,000 errors a month.
- Create two projects: `wayout-api` (Python / FastAPI) and `wayout-web` (Next.js).
- The SDKs aren't wired in yet. That's a cleanup task: add `SENTRY_DSN` to the API and `NEXT_PUBLIC_SENTRY_DSN` to the web app.

### 9. UptimeRobot (free)

- Add HTTP monitors on `https://<api-url>/health` and the web app's home page (every 5 minutes, email alerts).
- On Render Free, the API monitor also keeps the service awake while you test.

### 10. Domain (optional)

- Not needed: the `onrender.com` and `vercel.app` URLs work, with HTTPS.
- With a domain: `api` → CNAME to the Render host, `app` → CNAME to `cname.vercel-dns.com`.

### 11. Generated by you (no account)

- `INTERNAL_TOKEN`: run `openssl rand -hex 24`. The API refuses to start in prod with the default.
- `WORKOS_COOKIE_PASSWORD`: run `openssl rand -base64 32` (see WorkOS above).

### No longer needed

- **Vultr, SSH keys, Caddy, the VM scripts:** Render replaces them.
- **Google Gemini, TinyFish, Tiger Data, NASA FIRMS, AWS Bedrock:** removed from the code.

## 3. Where each variable lives

| Variable | Render (`wayout-api`) | Vercel | Notes |
|---|---|---|---|
| `ENV=prod` | ✓ (in `render.yaml`) | | |
| `PORT` | set by Render | | the API must listen on it |
| `MONGODB_URI` | ✓ secret | | |
| `INTERNAL_TOKEN` | ✓ secret | | the API and the mounted voice agent share it |
| `PUBLIC_API_URL` = your Render API URL | ✓ | | the voice agent calls back here |
| `CORS_ORIGINS` = the Vercel URL (not `*`) | ✓ | | |
| `ANTHROPIC_API_KEY` | ✓ secret | | |
| `CLAUDE_MODEL` | ✓ (in `render.yaml`) | | `claude-haiku-5-5` |
| `CARTESIA_API_KEY` | ✓ secret | | |
| `CARTESIA_AGENT_ID`, `CARTESIA_FROM_NUMBER_ID` | ✓ | | |
| `DEFAULT_HOUSEHOLD_ID` | ✓ | | inbound calls |
| `VOICE_MOUNT=true` | ✓ (in `render.yaml`) | | serves the phone agent at `/voice/<VOICE_KEY>` |
| `VOICE_KEY` | ✓ secret | | `openssl rand -hex 24`; the API won't start with the mount on and no key |
| `WORKOS_API_KEY` | ✓ secret | ✓ secret | WorkOS Production; both read the same key. Vercel Preview: the Staging key |
| `WORKOS_CLIENT_ID` | ✓ secret | ✓ | WorkOS Production; the API checks tokens against it. Vercel Preview: the Staging client ID |
| `WORKOS_ORGANIZATION_ID` | ✓ secret | | the "Way Out" organization (`org_…`); API only |
| `ADMIN_EMAILS` | ✓ secret | | comma-separated; a verified email here becomes `admin` on sign-in |
| `NEXT_PUBLIC_API_URL` | | ✓ | |
| `WORKOS_COOKIE_PASSWORD` | | ✓ secret | `openssl rand -base64 32`; seals the session cookie. Vercel Preview: its own |
| `NEXT_PUBLIC_WORKOS_REDIRECT_URI` | | ✓ | `https://<web-url>/callback`, listed in WorkOS. Vercel Preview: a preview URL listed in WorkOS Staging |
| `NEXT_PUBLIC_MAP_STYLE`, `NEXT_PUBLIC_MAP_STYLE_LIGHT`, `NEXT_PUBLIC_GEOCODER` | | optional | free public defaults |

Prod refuses to start without `WORKOS_API_KEY`, `WORKOS_CLIENT_ID` and `WORKOS_ORGANIZATION_ID` (`api/core/config.py`). Every secret on Render is `sync: false` in `render.yaml`: set its value in the Dashboard, never in the file.

**Local** (WorkOS Staging values, never Production):

| File | Variables |
|---|---|
| `.env` (repo root, read by the API) | `WORKOS_API_KEY`, `WORKOS_CLIENT_ID`, `WORKOS_ORGANIZATION_ID`, `ADMIN_EMAILS`, plus the rest of `.env.example` |
| `web/.env.local` (read by Next.js and Playwright) | `WORKOS_API_KEY`, `WORKOS_CLIENT_ID`, `WORKOS_COOKIE_PASSWORD`, `NEXT_PUBLIC_WORKOS_REDIRECT_URI=http://localhost:3000/callback`, `NEXT_PUBLIC_API_URL`, and the test users `E2E_ADMIN_EMAIL`, `E2E_OPERATOR_EMAIL`, `E2E_DRIVER_EMAIL`, `E2E_RESIDENT_EMAIL`, `E2E_PASSWORD` (see `web/.env.local.example`) |

**GitHub Actions secrets** (Settings → Secrets and variables → Actions), WorkOS Staging only, for the `roles` job:

| Secret | Value |
|---|---|
| `WORKOS_API_KEY_STAGING` | Staging API key |
| `WORKOS_CLIENT_ID_STAGING` | Staging client ID |
| `WORKOS_ORGANIZATION_ID_STAGING` | Staging "Way Out" organization ID |
| `E2E_ADMIN_EMAIL`, `E2E_OPERATOR_EMAIL`, `E2E_DRIVER_EMAIL`, `E2E_RESIDENT_EMAIL` | the four Staging test users |
| `E2E_PASSWORD` | their shared password |

The job makes a fresh `WORKOS_COOKIE_PASSWORD` each run, so it needs no secret. It runs on pushes to `main` and on PRs from this repo, and skips (passing) until all eight secrets exist.

The API no longer reads `TIGER_*`, `TINYFISH_*`, `PUBLIC_WEB_URL`, `FIRMS_MAP_KEY`, `COUNTY_PAGE_URL`, `AWS_*`, `BEDROCK_*`, `GEMINI_*` or `ALLOW_PAID_MODELS`. Delete them from any `.env` or host settings that still have them.

## 4. Go-live order (each step says how you know it worked)

1. **Local:** start local Mongo, the API and the web app (see CLAUDE.md or `/dev-up`). `curl localhost:8000/health` returns `ok:true`; the console loads and seeding works.
2. **Code prep** (Prompt 1): `docker build -f api/Dockerfile .` succeeds from the repo root. The container answers `/health` on `$PORT`, and `/voice/<VOICE_KEY>/status` answers if the voice agent is mounted.
3. **Atlas:** cluster, user, backups. The Render IPs come in step 4, then allowlist them.
4. **Render Blueprint** with the env values. The deploy is green, and `curl https://<api-url>/health` shows `"env":"prod"` and the commit sha. `/sim/*` is a 404 (the simulator is dev only).
5. **Vercel** with `NEXT_PUBLIC_API_URL` and the WorkOS variables; set `CORS_ORIGINS` on Render. Signing in at `https://<web-url>/login` with your `ADMIN_EMAILS` address lands on `/admin`. The console on the Vercel URL shows live updates, and there are no CORS errors in the browser console.
6. **Cartesia:** run `cartesia connect`. A test call to your own phone from the console works end to end (wake the service first on Free).
7. **Sentry + UptimeRobot.** Throw a test error and see it in Sentry. The monitors show Up.
8. `uv run --project api python scripts/smoke.py --base https://<api-url> --env prod` passes.
9. **Before real users:** Render → `wayout-api` → change instance type to Starter; Cartesia → Pro.

## 5. Old-account and old-server code to remove or fix

| File | Action |
|---|---|
| `infra/docker-compose.yml`, `infra/Caddyfile`, `infra/bootstrap-vm.sh`, `infra/deploy.sh` | delete (Render replaces them). Keep `infra/docker-compose.local.yml` for local Mongo |
| `.github/workflows/deploy.yml`, `.github/workflows/vm-mongo.yml` | delete. Render deploys on push to `main`; `ci.yml` keeps the tests |
| `infra/README.md` | rewrite as a short Render + local-dev runbook |
| `api/Dockerfile` | build from the repo root, listen on `$PORT` |
| `voice/README.md` | drop the old Cartesia agent ID and number and the hosted `cartesia env set/deploy`; document the `/voice` mount and `cartesia connect` |
| `api/tests/test_core.py:121,124` | replace origin `https://way-out.vercel.app` with a neutral one |

## 6. Shut down the hackathon stack (once yours works)

Ask the teammates who own these to:

- delete the old Vercel project and the Cartesia agent and number;
- destroy the old Vultr server, or at least remove the root key that was shared in chat from its `authorized_keys`;
- revoke any API keys they created.

Don't reuse any key that came from a teammate's account.
