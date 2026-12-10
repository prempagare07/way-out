---
name: release
description: Ship the current feature branch to production. Runs checks, pushes, opens a PR to main, waits for CI, merges, then confirms the deploy.
disable-model-invocation: true
argument-hint: "[short summary of the change]"
---

# Release to production

Summary from Prem: $ARGUMENTS

Stop and report at the first failure. Never force-push, never push to `main` directly, never skip CI.

1. **Branch.** Confirm the current branch is a `feat/…` or `fix/…` (or `chore/…`) branch, not `main`, and that `git status` is clean. Show `git log --oneline main..HEAD`.
2. **Checks.** Run the `verify` skill for everything the branch touches.
3. **Push. Ask Prem first.** Show the branch name and commit list, then wait for a clear yes. Then run `git push -u origin <branch>`.
4. **PR.** Open a PR to `main` with `gh pr create --base main`. Title in conventional-commit form; the body says what changed, why, and how it was checked. Note any change to `docs/CONTRACT.md` or any new dependency (with its one-line reason).
5. **CI.** Wait for checks (`gh pr checks --watch`). If one fails, read the log (`gh run view --log-failed`), fix it on the branch, and go back to step 2.
6. **Merge. Ask Prem first.** Once he says yes, run `gh pr merge --squash --delete-branch`.
7. **Deploy.** The merge to `main` makes Render rebuild and deploy `wayout-api` and Vercel deploy the web app. Watch both (`render` and `vercel` plugins, or their dashboards). Then:
   - `curl -fsS <API URL>/health` shows `"env":"prod"` and the new commit sha. On Render Free, the first request may take up to a minute while the service wakes.
   - The Vercel production deployment for `main` is Ready.
8. **Report** the PR link, the deployed sha, and anything that needs Prem's follow-up.

**Rollback:** Render dashboard → `wayout-api` → Events/Deploys → roll back to the previous good deploy. Vercel: promote the previous deployment. Ask Prem before either.
