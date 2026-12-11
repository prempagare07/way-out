# Way Out: instructions for Claude Code

Way Out is a wildfire evacuation dispatch product. It has three parts:

- a FastAPI + MongoDB API (`api/`)
- a Next.js web app for operators, drivers and residents (`web/`)
- a Cartesia phone agent (`voice/`)

It started as a four-person hackathon project. Prem now owns it solo and is turning it into a real product.

@AGENTS.md

## Where this file differs from AGENTS.md (this file wins)

AGENTS.md was written for a team of four. For solo work:

- `main` is the only long-lived branch. Work on `feat/<slug>` or `fix/<slug>` branches cut from `main`, and merge through a PR once the checks pass. Ignore the AGENTS.md references to `develop` and `staging`.
- **Ask Prem before every `git push`, PR merge, deploy, or change to a live service** (Vercel, Render, Atlas, Cartesia). Local commits on a feature branch are fine.
- Never read, print or commit secrets. Keep `.env` and `*.env` files out of output; show variable names only.
- Hackathon-only code is being removed. Before you build on a file, check docs/PRODUCT-CLEANUP.md to see whether it is going away.

## UI work (anything in `web/`)

- Load the **frontend-design** skill (`frontend-design:frontend-design`) before you design or restyle any page, component or layout. Use it for new screens, redesigns and visual polish, not one-line fixes.
- The skill guides the look; the product rules in AGENTS.md still win:
  - map-first;
  - red only for fire or a person who needs help;
  - one primary action per screen;
  - shadcn/ui + Tailwind, MapLibre + deck.gl, no new UI kits;
  - driver screens: 48 px tap targets, one-handed, readable in sunlight.
- Keep the existing look (dark map theme, colors and type in `web/app/globals.css`) unless Prem asks for a redesign.
- Check every UI change in a browser at desktop and phone widths (the `playwright` plugin, if installed). Fix anything that overlaps, overflows or fails contrast before calling it done.

## Read when relevant (not loaded every session)

- docs/ARCHITECTURE.md: how the parts fit together.
- docs/CONTRACT.md: endpoints, live events and shared fields. Don't break them; change the contract in the same PR.
- docs/MIGRATION.md: accounts, the free-tier hosting plan, and where each variable lives.
- docs/PRODUCT-CLEANUP.md: what to remove, what to switch off in prod, and what to build next.
- docs/CLAUDE-CODE.md: the skills, plugins and MCP servers for this repo.

## Commands

- Local MongoDB: `docker compose -f infra/docker-compose.local.yml up -d`, then use `MONGODB_URI=mongodb://localhost:27017/?directConnection=true`.
- API: `uv sync --project api && uv run --project api uvicorn api.main:app --reload --port 8000` (docs at :8000/docs).
- Web: `cd web && pnpm i && pnpm dev` (http://localhost:3000, with `NEXT_PUBLIC_API_URL=http://localhost:8000`).
- Checks: use the `verify` skill, or run `scripts/verify.sh [api|web|all|changed]` (default `changed`). It prints one line per check and only the tail of a failure. Tests use an in-memory mock Mongo unless `MONGODB_TEST_URI` is set.

## Checks and reviews

- `verify` on every commit (it's cheap).
- `/code-review` once per PR at medium effort; high only for PRs that touch auth, dispatch or admin.
- `/security-review` only when a PR touches auth, API routes or user input.
- `/simplify` weekly, not per PR.
- Run the tests against real MongoDB (`scripts/verify.sh --real-db`) when a change touches requests, assignments, dispatch or the database layer: only a real database proves atomic accept.
- Never skip, weaken or delete a test to get a pass. If a test looks wrong, say why and ask Prem.
- Search with grep/rg before reading. Read large files with offset/limit, never whole. Pipe long command output through tail or grep.

## Budget rules

- Use free tiers first. Total paid spend stays under $20 a month (see docs/MIGRATION.md).
- Live calls use Claude Haiku 5.5 (`claude-haiku-5-5`) through the Anthropic API, with the rule interpreter as the fallback. Simulations, stand-in calls and evals use the free rule interpreter; never point them at a paid model.
- Ask before running `evals/run.py --judge claude`. The judge is Opus and bills the account.
- Run the 6,000-home simulations locally, never against the free Atlas cluster.
