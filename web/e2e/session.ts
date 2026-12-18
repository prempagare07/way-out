/**
 * Signed-in sessions for the `roles` project (WorkOS staging, hosted AuthKit), and the console-error check.
 *
 * WorkOS refresh tokens are single-use: two tests sharing one saved session would race to refresh it. So each
 * describe block of a spec file signs in afresh (`freshSession`), into a session file of its own, and every test writes
 * the session back when it ends, so the next test starts from the latest refresh token. The project runs with
 * one worker (playwright.config.ts), so nothing else uses that file meanwhile.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";
import { landingFor, type Role } from "../lib/roles";
import { E2E_USERS } from "./users";

const AUTH_DIR = "e2e/.auth";

/** Sign in through the hosted AuthKit page (email, then password) and check the role's landing screen. */
export async function signIn(page: Page, role: Role, appOrigin: string) {
  const emailVar = E2E_USERS.find((u) => u.role === role)!.emailVar;
  await page.goto("/login");
  await page.waitForURL(/authkit\.app|workos\.com/);
  // A redirect URI WorkOS doesn't know: a dashboard setting, not a test failure to retry.
  expect(page.url(), "WorkOS staging must list http://localhost:3000/callback as a redirect URI").not.toContain(
    "redirect-uri-invalid",
  );
  await page.getByRole("textbox", { name: /email/i }).fill(process.env[emailVar]!);
  await page.getByRole("button", { name: /^continue( with email)?$/i }).click();
  const password = page.getByRole("textbox", { name: /^password$/i });
  await password.fill(process.env.E2E_PASSWORD!);
  await password.press("Enter");

  const landing = landingFor(role);
  // Back on the app, past /callback and /welcome: that's where this role lands.
  await page.waitForURL((u) => u.origin === appOrigin && !["/callback", "/welcome"].includes(u.pathname), {
    timeout: 30_000,
  });
  expect(new URL(page.url()).pathname, `${role} lands on ${landing}`).toBe(landing);
}

/** Inside a test.describe: sign in as `role` once for this block, and keep the session file current.
 * `key` names the block's session file (e2e/.auth, gitignored); unique across the project. */
export function freshSession(role: Role, key: string) {
  const file = `${AUTH_DIR}/${key.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}.json`;
  test.use({ storageState: file });
  test.beforeAll(async ({ browser }, info) => {
    await signInTo(browser, role, info.project.use.baseURL!, file);
  });
  // A test may have refreshed the session (rotating the refresh token): save it for the next test.
  test.afterEach(async ({ context }) => {
    await context.storageState({ path: file });
  });
}

async function signInTo(browser: Browser, role: Role, baseURL: string, file: string) {
  // Empty on purpose: inside a test, newContext inherits test.use({ storageState }), the very file being written.
  const context = await browser.newContext({ baseURL, storageState: { cookies: [], origins: [] } });
  try {
    const page = await context.newPage();
    await signIn(page, role, new URL(baseURL).origin);
    await context.storageState({ path: file });
  } finally {
    await context.close();
  }
}

/**
 * Next dev-mode noise, exactly these and nothing else: the dev server's hot-reload socket dropping (between
 * tests, or when a page navigates away) and its Fast Refresh notices. Our own pages log no other console
 * errors in dev (checked on /, /about and the console with the API mocked), so anything else fails the test.
 */
export const DEV_NOISE: RegExp[] = [
  /^WebSocket connection to 'ws:\/\/localhost:\d+\/_next\/webpack-hmr' failed/,
  /^\[Fast Refresh\] /,
];

/** Page errors and console errors, minus DEV_NOISE. Assert it's empty at the end of the test. */
export function watchErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error" && !DEV_NOISE.some((re) => re.test(m.text()))) errors.push(m.text());
  });
  return errors;
}

/** Seconds-since-epoch `exp` of a JWT, in ms (to drive a paused clock to the renewal). */
export function jwtExpiryMs(token: string): number {
  const exp = (JSON.parse(Buffer.from(token.split(".")[1] ?? "", "base64url").toString()) as { exp?: number }).exp;
  expect(typeof exp, "the access token has an exp").toBe("number");
  return exp! * 1000;
}
