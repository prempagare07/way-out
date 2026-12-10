# Working on Way Out with Claude Code

How Claude Code is set up for this repo: what skills, MCP and plugins are, which ones to install, and the prompts that start each piece of work.

## The pieces

| Piece | What it is | Where it lives | How you use it |
|---|---|---|---|
| **CLAUDE.md** | Standing instructions loaded at the start of every session. `@path` lines import other files (ours imports AGENTS.md). | `CLAUDE.md` (in git) | Automatic. `/memory` shows what's loaded. |
| **Skill** | A folder with a `SKILL.md` (instructions, plus optional scripts or templates). Claude sees only each skill's name and description until a task matches; then it reads the whole thing. | Project: `.claude/skills/<name>/SKILL.md` (in git). Personal: `~/.claude/skills/<name>/SKILL.md` | Type `/<name>`, or describe the task and Claude picks it. `disable-model-invocation: true` means only you can start it. |
| **MCP server** | A connection to an outside tool (GitHub, MongoDB, Vercel, a browser…) that gives Claude new tools. | `claude mcp add …` (stored per user or project), or bundled in a plugin | `/mcp` shows connected servers and lets you sign in. |
| **Plugin** | A bundle of skills, subagents, hooks and MCP servers, installed from a marketplace. | The official marketplace `claude-plugins-official` is built in. | `/plugin` → **Discover**, or `/plugin install <name>@claude-plugins-official`, or `claude plugin install <name>@claude-plugins-official` from your shell. |
| **Hook** | A command that runs automatically on an event (before a tool runs, after an edit, at the end of a turn). | `.claude/settings.json`, or a plugin | Ask Claude to add one, or use the `hookify` plugin. |
| **Subagent** | A helper Claude starts with its own context for a focused job (exploring, reviewing). | Plugins (`feature-dev`, `pr-review-toolkit`) or `.claude/agents/` | Claude uses them itself. You can also ask: "use a subagent to review this". |

Everything you add costs context in every session. Run `/doctor` now and then: it lists unused skills, MCP servers and plugins against their context cost. `/context` shows what's using the context window right now.

## 1. Plugins to install

Run these in your terminal (or `/plugin install …` inside a session), then restart Claude Code or run `/reload-plugins`.

**Core workflow**
```bash
claude plugin install superpowers@claude-plugins-official        # plan, tests first, debugging, review
claude plugin install feature-dev@claude-plugins-official        # explore/architect/build agents for big features (auth, routing)
claude plugin install pr-review-toolkit@claude-plugins-official  # review agents before you merge
claude plugin install security-guidance@claude-plugins-official  # flags risky code as it's written (Phase 0)
```

**Code intelligence**
```bash
claude plugin install pyright-lsp@claude-plugins-official        # Python types for api/ and voice/
claude plugin install typescript-lsp@claude-plugins-official     # TypeScript for web/
claude plugin install context7@claude-plugins-official           # current docs: Next.js, FastAPI, MapLibre, deck.gl, motor
```

**Your services** (each includes an MCP server; sign in once via `/mcp`)
```bash
claude plugin install github@claude-plugins-official             # issues, PRs, Actions runs
claude plugin install vercel@claude-plugins-official             # web deploys, build logs, env vars
claude plugin install render@claude-plugins-official             # API deploys, logs, render.yaml validation
claude plugin install mongodb@claude-plugins-official            # inspect collections, indexes, queries
claude plugin install playwright@claude-plugins-official         # click through console/driver/resident flows as e2e tests
```

**UI** (installed)
```bash
claude plugin install frontend-design@claude-plugins-official    # design direction for every web/ change (CLAUDE.md requires it)
```

**Later**
- `sentry`: once the Sentry SDK is in (Phase 3), so Claude can read stack traces.
- `hookify`: for example, block any command that prints `.env` or runs `git push --force`.
- `skill-creator`: to write and test more project skills.
- `claude-md-management`: to keep CLAUDE.md current.

There's no Cartesia plugin; `context7` covers its docs.

**MongoDB safety:** point the MongoDB MCP at your **local** database. If you ever connect it to Atlas, use a separate **read-only** database user. Never give Claude the prod read-write URI.

## 2. Skills in this repo

The skills arrived in `skills-to-install/` because Claude couldn't write into `.claude/` remotely. Move them once from the repo root:

```bash
mkdir -p .claude && mv skills-to-install .claude/skills
```

| Skill | What it does | Started by |
|---|---|---|
| `verify` | Lint, format check and tests for `api/` and `web/`. Claude Code runs a project skill named `verify` before each commit (except docs- or tests-only changes; needs Claude Code v2.1.286 or later). | Claude, automatically; or `/verify` |
| `dev-up` | Starts local Mongo, the API and the web app, seeds a small world, and checks `/health`. | `/dev-up`, or "start the app locally" |
| `release` | Branch → checks → push (asks you) → PR → CI → merge (asks you) → deploy → checks `/health` shows the new commit. | Only you: `/release` |

## 3. Prompts to start each piece of work

Open Claude Code in the repo folder (`cd ~/Desktop/PMP/way-out-develop && claude`) and paste one prompt per session.

### Prompt 1: migrate to your accounts

```
Read CLAUDE.md and docs/MIGRATION.md. Goal: Way Out runs on my own accounts, free tiers first, under $20/month.

1. Check git: only README.md is tracked. Make sure .gitignore covers .env, *.env and .env.* (keep .env.example), list any file that looks like a secret (names only), then commit everything on main as "chore: import Way Out code". Ask before pushing.
2. On a branch chore/own-accounts, fix the old-account references in docs/MIGRATION.md §5 (old Cartesia agent ID and number, the way-out.vercel.app test origin). Cartesia IDs come from config only. Update .env.example to the variables in MIGRATION §3 only.
3. Move hosting to Render (docs/MIGRATION.md §2 and §5):
   - Make api/Dockerfile build from the repo root (no named build context) and listen on $PORT. Version comes from GIT_SHA, else RENDER_GIT_COMMIT.
   - Mount the Cartesia voice app (voice/main.py's VoiceAgentApp.fastapi_app) into the API at /voice behind a setting. Add cartesia-line to the API dependencies. Test that /voice/status answers and that the websocket path works under the /voice prefix. If it doesn't, tell me and plan a second Render service instead.
   - Add render.yaml: one Docker web service wayout-api, plan free, region oregon, healthCheckPath /health, ENV=prod, every secret with sync: false. Validate it with the render plugin if installed.
   - Delete the VM setup listed in MIGRATION §5 (keep infra/docker-compose.local.yml). Rewrite infra/README.md as a short Render + local-dev runbook.
   - Prove it: `docker build -f api/Dockerfile .` from the repo root, run the container with PORT=10000, and curl /health.
4. Use the verify skill, then show me the diff summary and wait for my go-ahead to push.
5. Then walk me through MIGRATION §4 one step at a time. After each step, run the check it lists and tell me what passed.
```

### Prompt 2: close the open endpoints (Phase 0)

```
Read CLAUDE.md and docs/PRODUCT-CLEANUP.md Phase 0. On branch fix/lock-down-endpoints:
1. Don't register the sim router when ENV=prod. Protect POST /calls/dial and GET /calls* with the internal token for now.
2. Make the API refuse to start in prod with the default INTERNAL_TOKEN or CORS_ORIGINS=*.
3. Write tests first: each listed route returns 401 without a token in prod mode.
Run verify, then show me the diff and wait before pushing.
Then propose (don't build yet) the login and roles design for operator / driver / resident: options with free tiers, data model, contract changes. Use the superpowers brainstorming skill for this.
```

### Prompt 3: remove the hackathon code (Phase 1 and 2)

```
Read CLAUDE.md and docs/PRODUCT-CLEANUP.md Phases 1 and 2. On branch chore/remove-hackathon, remove everything in the Phase 1 table and rewrite the hackathon copy listed there. Then on chore/gate-sim, switch off the Phase 2 items when ENV=prod. Keep every test that covers the dispatch core green; delete only tests for removed code. Update docs/ARCHITECTURE.md and docs/CONTRACT.md for removed endpoints. Run verify after each branch and ask before pushing.
```

### Prompt 4: UI work (any time after Prompt 1)

```
Read CLAUDE.md (UI work section). Load the frontend-design skill first. Task: <describe the screen or change, e.g. "redesign the resident sign-up page that replaces /try">.
Before coding, show me the design direction in a few lines: layout, hierarchy, states (empty, loading, error) and how it fits the AGENTS.md UI rules. Then build it on branch feat/<slug>, check it at desktop and phone widths, run verify, and wait before pushing.
```

## 4. Daily habits

- Start bigger work in plan mode, or with "brainstorm first" (superpowers). Read the plan before letting Claude edit.
- One branch per change. `verify` runs before commits; `/release` ships.
- When Claude keeps getting something wrong in this repo, ask it to add the rule to CLAUDE.md.
- Check `/doctor` monthly and remove plugins you don't use.

Docs: [Skills](https://code.claude.com/docs/en/skills) · [MCP](https://code.claude.com/docs/en/mcp) · [Plugins](https://code.claude.com/docs/en/discover-plugins) · [CLAUDE.md and memory](https://code.claude.com/docs/en/memory) · [Plugin catalog](https://claude.com/plugins)
