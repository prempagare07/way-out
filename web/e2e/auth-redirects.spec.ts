import { expect, test, type APIResponse } from "@playwright/test";

/**
 * Signed out: every app screen sends you to sign in; the landing pages and static files stay public.
 * No WorkOS account needed: redirects are checked without following them (a followed redirect would reach the
 * real WorkOS, which page.route can't catch), so any WorkOS settings work: CI uses placeholders.
 */
const API = "http://localhost:8000";
const WORKOS = /^https:\/\/(api\.workos\.com|[a-z0-9-]+\.authkit\.app)\//;
// What the dev server was started with (web/.env.local, or the CI placeholders); the config loads .env.local.
const CLIENT_ID = process.env.WORKOS_CLIENT_ID ?? "";
const REDIRECT_URI = process.env.NEXT_PUBLIC_WORKOS_REDIRECT_URI ?? "";

/** A redirect straight to WorkOS's hosted sign-in, for this app, coming back to our callback. */
function expectAuthKitRedirect(res: APIResponse, what: string) {
  expect([302, 303, 307], what).toContain(res.status());
  const location = new URL(res.headers()["location"] ?? "", "http://not-workos.invalid");
  expect(location.protocol, what).toBe("https:");
  expect(location.hostname, what).toMatch(/(^|\.)workos\.com$/);
  expect(location.pathname, what).toBe("/user_management/authorize");
  const q = location.searchParams;
  expect(q.get("client_id"), what).toBe(CLIENT_ID);
  expect(q.get("redirect_uri"), what).toBe(REDIRECT_URI);
  expect(q.get("response_type"), what).toBe("code");
  expect(q.get("provider"), what).toBe("authkit");
  // sealed with the cookie password: the return path and PKCE verifier, unreadable to the browser
  expect(q.get("state") ?? "", what).toMatch(/^Fe26\.2\*\S{40,}$/);
  expect(q.get("code_challenge") ?? "", what).not.toBe("");
}

test.beforeAll(() => {
  expect(CLIENT_ID, "WORKOS_CLIENT_ID (any value) for the dev server").not.toBe("");
  expect(REDIRECT_URI, "NEXT_PUBLIC_WORKOS_REDIRECT_URI for the dev server").toMatch(/^https?:\/\/[^/]+\/callback$/);
});

for (const path of ["/console", "/calls", "/driver", "/driver/fleet", "/me", "/admin"]) {
  test(`signed out: ${path} goes to sign-in`, async ({ request }) => {
    const res = await request.get(path, { maxRedirects: 0 });
    expectAuthKitRedirect(res, path);
    expect(res.headers()["set-cookie"] ?? "", path).not.toMatch(/wos-session=[^;]/);
  });
}

test("signed out: the landing page and /about stay public and only ask the API for /health", async ({ page }) => {
  const apiCalls: { path: string; auth: string | undefined }[] = [];
  await page.routeWebSocket(`${API.replace("http", "ws")}/live`, () => {});
  await page.route(`${API}/**`, (route) => {
    const path = new URL(route.request().url()).pathname;
    apiCalls.push({ path, auth: route.request().headers()["authorization"] });
    return route.fulfill({ status: 200, json: path === "/health" ? { ok: true, env: "prod", version: "t", gitSha: "t" } : {} });
  });

  for (const path of ["/", "/about"]) {
    const res = await page.goto(path);
    expect(res?.status()).toBe(200);
    expect(new URL(page.url()).pathname).toBe(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  }
  await page.waitForLoadState("networkidle");
  expect(apiCalls.filter((c) => c.path !== "/health")).toEqual([]);
});

test("signed out: static files are served without a sign-in redirect", async ({ request }) => {
  for (const path of ["/icon.svg", "/manifest.webmanifest", "/maplibre-gl-worker.mjs"]) {
    const res = await request.get(path, { maxRedirects: 0 });
    expect(res.status(), path).toBe(200);
  }
});

test("/signup?as=driver remembers the driver intent in an httpOnly cookie, then goes to sign-up", async ({ request }) => {
  const res = await request.get("/signup?as=driver", { maxRedirects: 0 });
  expectAuthKitRedirect(res, "/signup?as=driver");
  expect(res.headers()["location"] ?? "").toMatch(WORKOS);
  const cookie = res
    .headersArray()
    .filter((h) => h.name.toLowerCase() === "set-cookie")
    .map((h) => h.value)
    .find((v) => v.startsWith("wo_signup_as="));
  expect(cookie).toBeDefined();
  expect(cookie).toMatch(/^wo_signup_as=driver;/);
  expect(cookie).toMatch(/HttpOnly/i);
  expect(cookie).toMatch(/SameSite=lax/i);
  expect(cookie).toMatch(/Max-Age=1800/i);
});

test("/signup with an unknown intent sets no cookie", async ({ request }) => {
  const res = await request.get("/signup?as=admin", { maxRedirects: 0 });
  const cookies = res.headersArray().filter((h) => h.name.toLowerCase() === "set-cookie" && h.value.startsWith("wo_signup_as="));
  expect(cookies).toEqual([]);
});

test("/login starts AuthKit sign-in", async ({ request }) => {
  const res = await request.get("/login", { maxRedirects: 0 });
  expectAuthKitRedirect(res, "/login");
  expect(res.headers()["location"] ?? "").toMatch(WORKOS);
});
