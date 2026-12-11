# Contributing: branches, checks, deploys

Way Out has one owner. `main` is the only long-lived branch, and it is what runs in production.

## Branches

- Work on `feat/<slug>` or `fix/<slug>`, cut from the latest `main`.
- Merge into `main` through a pull request once CI is green, with **squash**, then delete the branch.
- Every pull request gets a Vercel preview URL for the web app.

## Commits

Conventional commits, small and frequent:
`feat(agent): status templates for reassigning` · `fix(dispatch): frozen accepted runs` · `docs(contract): add vehicle.safety event` · `test(requests): illegal transition raises`

## Pull requests

Say what changed, why, whether the contract changed, and how it was tested.

- Contract changes (`docs/CONTRACT.md`) go in the same PR as the code and are called out in the PR body.
- A new dependency needs a one-line reason in the PR body.

## CI/CD (`.github/workflows/`)

- `ci.yml` (every PR and every push to `main`): `api`: ruff + pytest against a real MongoDB. `web`: eslint + typecheck + build.
- Deploys: Render rebuilds `wayout-api` from `render.yaml` on push to `main`; Vercel deploys the web app.
- `GET /health` returns `{env, version, gitSha}`, so you always know what's running.

## Environments

| | Local dev | Production |
|---|---|---|
| Database | local MongoDB (`infra/docker-compose.local.yml`), `wayout_dev` | Atlas, `wayout_prod` |
| Simulation routes | on | off |
| Secrets | `.env` and `web/.env.local` (git-ignored) | Render and Vercel dashboards |

## Secrets

Never commit keys. If a key is ever pasted in chat or committed, rotate it.
