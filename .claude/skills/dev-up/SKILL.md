---
name: dev-up
description: Start Way Out locally (MongoDB in Docker, the FastAPI API, the Next.js web app), seed a small simulated world, and check it works. Use when asked to run, start, or test the app locally.
---

# Start Way Out locally

Run each step from the repo root and check its result before the next.

1. **Database.** Local MongoDB runs as a single-node replica set, which change streams need.
   ```bash
   docker compose -f infra/docker-compose.local.yml up -d --wait
   ```
2. **Env file.** The API reads `.env` from the repo root.
   - If `.env` is missing, copy `.env.example` to `.env` and set `ENV=dev` and `MONGODB_URI=mongodb://localhost:27017/?directConnection=true`.
   - Never print `.env`. Check variables by name only (for example `grep -c '^MONGODB_URI=' .env`).
3. **API** (run in the background):
   ```bash
   uv sync --project api && uv run --project api uvicorn api.main:app --reload --port 8000
   ```
   Check: `curl -fsS localhost:8000/health` returns `"ok":true` and `"env":"dev"`.
4. **Seed a small world** (200 canyon homes; everyone answers instantly, no calls):
   ```bash
   curl -fsS -X POST 'localhost:8000/sim/seed?scenario=pocket-fire&census=instant'
   ```
   Use `scenario=scottsdale-fire` (about 6,000 homes) only locally, never against Atlas.
5. **Web** (run in the background):
   ```bash
   cd web && pnpm i && pnpm dev
   ```
   The web app defaults to `http://localhost:8000` for the API. Check that `curl -fsS localhost:3000` returns HTML.
6. **Report** the URLs: web http://localhost:3000 (console at `/console`, driver at `/driver`), API docs at http://localhost:8000/docs.

To stop: end the two background processes, then `docker compose -f infra/docker-compose.local.yml down` (add `-v` only if Prem wants the data wiped).
