---
name: verify
description: Run Way Out's lint, format and test checks for the API (api/) and web app (web/), and report what failed. Use before every commit and after any code change.
context: fork
model: haiku
effort: low
background: false
---

# Verify

Run from the repo root:

```bash
scripts/verify.sh $ARGUMENTS
```

`$ARGUMENTS` is one of `api`, `web`, `all` or `changed`. Leave it empty for `changed`: the parts touched by this branch plus uncommitted files.

Add `--real-db` when this lists `api/requests.py`, `api/assignments.py`, `api/dispatch/` or `api/core/db.py`:

```bash
{ git diff --name-only main...HEAD; git diff --name-only HEAD; } | grep -E '^api/(requests\.py|assignments\.py|dispatch/|core/db\.py)'
```

Return the script's output exactly as printed, and its exit code. Don't read source files, don't explain the failures, and don't attempt fixes.
