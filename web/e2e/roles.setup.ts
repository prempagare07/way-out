import { expect, test as setup } from "@playwright/test";
import { landingFor } from "../lib/roles";
import { authFile, E2E_USERS, e2eMissing } from "./users";

/**
 * Signs in each WorkOS staging test user through the hosted AuthKit page (email, then password), checks they
 * land on their role's screen, and saves the session for the `roles` project. Needs the API on :8000
 * (/welcome calls POST /me/join). /me and /admin are built in Task 8: landing there on a 404 is fine for now.
 */
const API = "http://localhost:8000";
const missing = e2eMissing();

for (const { role, emailVar } of E2E_USERS) {
  setup(`sign in as ${role}`, async ({ page, request }) => {
    setup.skip(process.env.E2E_ROLES !== "1", "signed-in checks run with `pnpm test:e2e:roles`");
    setup.skip(missing.length > 0, `missing ${missing.join(", ")} in web/.env.local`);
    const health = await request.get(`${API}/health`).catch(() => null);
    expect(health?.ok(), `start the API on ${API} first (CLAUDE.md "Commands")`).toBeTruthy();

    await page.goto("/login");
    await page.waitForURL(/authkit\.app|workos\.com/);
    // A redirect URI WorkOS doesn't know: a dashboard setting, not a test failure to retry.
    expect(page.url(), "WorkOS staging must list http://localhost:3000/callback as a redirect URI").not.toContain(
      "redirect-uri-invalid",
    );

    await page.getByRole("textbox", { name: /email/i }).fill(process.env[emailVar]!);
    await page.getByRole("button", { name: /^continue$/i }).click();
    const password = page.getByLabel(/^password$/i);
    await password.fill(process.env.E2E_PASSWORD!);
    await password.press("Enter");

    const landing = landingFor(role);
    const app = new URL(setup.info().project.use.baseURL!).origin;
    // Back on the app, past /callback and /welcome: that's where this role lands.
    await page.waitForURL((u) => u.origin === app && !["/callback", "/welcome"].includes(u.pathname), { timeout: 30_000 });
    expect(new URL(page.url()).pathname, `${role} lands on ${landing}`).toBe(landing);
    await page.context().storageState({ path: authFile(role) });
  });
}
