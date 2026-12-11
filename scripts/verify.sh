#!/usr/bin/env bash
# Way Out checks, quiet: one line per check, and only the tail of a failing one.
#   scripts/verify.sh [api|web|all|changed] [--real-db]   (default: changed)
# changed = the parts touched by this branch (vs main) plus uncommitted and untracked files.
# --real-db: run pytest against real MongoDB (MONGODB_TEST_URI, default local Docker Mongo), which is the
#            only thing that proves atomic accept. Implies the API checks.
# Exit code: 0 if every check passed, 1 if any failed, 2 for bad usage.
set -uo pipefail

target=changed
real_db=0
for arg in "$@"; do
  case "$arg" in
    --real-db) real_db=1 ;;
    api | web | all | changed) target="$arg" ;;
    *)
      echo "usage: scripts/verify.sh [api|web|all|changed] [--real-db]" >&2
      exit 2
      ;;
  esac
done
root="$(git rev-parse --show-toplevel)" || exit 2
cd "$root" || exit 2

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

run_api=0
run_web=0
case "$target" in
  api) run_api=1 ;;
  web) run_web=1 ;;
  all) run_api=1; run_web=1 ;;
  changed)
    files="$(
      {
        git diff --name-only main...HEAD 2>/dev/null
        git diff --name-only HEAD
        git ls-files --others --exclude-standard
      } | sort -u
    )"
    if printf '%s\n' "$files" | grep -qE '^(api|data|evals|voice)/'; then run_api=1; fi
    if printf '%s\n' "$files" | grep -qE '^web/'; then run_web=1; fi
    ;;
esac
if [ "$real_db" -eq 1 ]; then
  run_api=1
  export MONGODB_TEST_URI="${MONGODB_TEST_URI:-mongodb://localhost:27017/?directConnection=true}"
  if ! (cd api && uv run python -c "import os, pymongo; pymongo.MongoClient(os.environ['MONGODB_TEST_URI'], serverSelectionTimeoutMS=2000).admin.command('ping')") >/dev/null 2>&1; then
    echo "FAIL  --real-db: MongoDB isn't answering at MONGODB_TEST_URI (default: local Docker Mongo)." >&2
    echo "      Start it: docker compose -f infra/docker-compose.local.yml up -d --wait" >&2
    exit 1
  fi
fi

if [ "$run_api" -eq 0 ] && [ "$run_web" -eq 0 ]; then
  echo "nothing to check: no changes in api/, data/, evals/, voice/ or web/"
  exit 0
fi

failed=0
n=0

# check <name> <dir> <command...>: runs quietly, prints PASS/FAIL and seconds, and the last 30 lines on FAIL.
check() {
  local name="$1" dir="$2"
  shift 2
  n=$((n + 1))
  local log="$tmp/$n.log" start=$SECONDS status
  (cd "$dir" && "$@") >"$log" 2>&1
  status=$?
  if [ "$status" -eq 0 ]; then
    printf 'PASS  %-20s %3ss\n' "$name" "$((SECONDS - start))"
  else
    failed=1
    printf 'FAIL  %-20s %3ss\n' "$name" "$((SECONDS - start))"
    tail -n 30 "$log" | sed 's/^/      /'
  fi
}

if [ "$run_api" -eq 1 ]; then
  check "api ruff check" api uv run ruff check .
  check "api ruff format" api uv run ruff format --check .
  if [ "$real_db" -eq 1 ]; then
    check "api pytest (real db)" api uv run pytest -q -x --tb=short -p no:warnings
  else
    check "api pytest" api uv run pytest -q -x --tb=short -p no:warnings
  fi
fi
if [ "$run_web" -eq 1 ]; then
  check "web lint" web pnpm lint
  check "web typecheck" web pnpm typecheck
fi

exit "$failed"
