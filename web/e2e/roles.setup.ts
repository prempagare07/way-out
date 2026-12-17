import { expect, test as setup } from "@playwright/test";
import { signIn } from "./session";
import { E2E_USERS, e2eMissing } from "./users";

/**
 * Signs in each WorkOS staging test user through the hosted AuthKit page and checks they land on their role's
 * screen: a quick check that staging is set up before the `roles` project runs. Each roles spec signs in again
 * for itself (e2e/session.ts freshSession), since refresh tokens are single-use. Needs the API on :8000
 * (/welcome calls POST /me/join).
 */
const API = "http://localhost:8000";
const missing = e2eMissing();

for (const { role } of E2E_USERS) {
  setup(`sign in as ${role}`, async ({ page, request }) => {
    setup.skip(process.env.E2E_ROLES !== "1", "signed-in checks run with `pnpm test:e2e:roles`");
    setup.skip(missing.length > 0, `missing ${missing.join(", ")} in web/.env.local`);
    const health = await request.get(`${API}/health`).catch(() => null);
    expect(health?.ok(), `start the API on ${API} first (CLAUDE.md "Commands")`).toBeTruthy();
    await signIn(page, role, new URL(setup.info().project.use.baseURL!).origin);
  });
}
