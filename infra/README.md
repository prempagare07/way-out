# Infra runbook: Render (prod) and local dev

Two environments only: **local dev** on your laptop and **prod** on Render. The web app is on Vercel, and
its preview deployments are the "staging". Accounts, costs and where each variable lives: docs/MIGRATION.md.

## Local dev

```bash
docker compose -f infra/docker-compose.local.yml up -d    # MongoDB as a replica set (change streams for /live)
export MONGODB_URI="mongodb://localhost:27017/?directConnection=true"
uv sync --project api && uv run --project api uvicorn api.main:app --reload --port 8000   # :8000/docs
cd web && pnpm i && pnpm dev                              # :3000, NEXT_PUBLIC_API_URL=http://localhost:8000
```

Add `VOICE_MOUNT=true VOICE_KEY=<openssl rand -hex 24>` to the API command to serve the phone agent at
`/voice/<VOICE_KEY>` (`curl localhost:8000/voice/<VOICE_KEY>/status`).
Keep the 6,000-home simulations local, never on the free Atlas cluster.

Build and run the production image exactly as Render does:

```bash
docker build -f api/Dockerfile --build-arg GIT_SHA=$(git rev-parse --short HEAD) -t wayout-api .
docker run --rm -e PORT=10000 -e VOICE_MOUNT=true -e VOICE_KEY=<key> -p 10000:10000 wayout-api
curl localhost:10000/health          # {"ok":true,"env":"dev",...}; MONGODB_URI is needed for real requests
```

## Prod: Render service `wayout-api`

- Defined in `render.yaml` (one Docker web service, built from the repo root with `api/Dockerfile`). It deploys
  on each push to `main` once CI passes, and only when `api/`, `data/`, `voice/` or `render.yaml` change.
- First setup: Render → **New → Blueprint** → the repo. Fill in every `sync: false` variable when asked
  (docs/MIGRATION.md §3). Later changes to those values go in the Dashboard → `wayout-api` → Environment.
- Version: `/health` shows `gitSha` from Render's `RENDER_GIT_COMMIT`.
- Phone agent: `https://<api-url>/voice/<VOICE_KEY>`. Point Cartesia at it with
  `cartesia connect --url https://<api-url>/voice/<VOICE_KEY>`. To rotate the key, change `VOICE_KEY` on Render, then
  run `cartesia connect` again with the new URL.

Check a deploy:

```bash
curl https://<api-url>/health          # "env":"prod" and the commit sha
curl https://<api-url>/voice/<VOICE_KEY>/status    # {"status":"ok",...}
uv run --project api python scripts/smoke.py --base https://<api-url> --env prod
```

### Free plan caveats

- Sleeps after 15 idle minutes; the first request then takes up to a minute. While asleep, `/live`, the
  background workers and incoming calls all stop. Wake it before a test call.
- 512 MB of RAM; the disk is wiped on each deploy (data lives in Atlas).
- Before real residents depend on it: Dashboard → `wayout-api` → Instance type → **Starter** ($7/mo, never sleeps).

### Roll back

Dashboard → `wayout-api` → Events → pick the last good deploy → **Rollback**.
