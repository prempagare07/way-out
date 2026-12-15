import { expect, test } from "@playwright/test";

/**
 * Signed out: every app screen sends you to sign in; the landing pages and static files stay public.
 * No WorkOS account needed: requests to WorkOS are answered here, so the test only checks where we were sent.
 */
const API = "http://localhost:8000";
const WORKOS = /^https:\/\/(api\.workos\.com|[a-z0-9-]+\.authkit\.app)\//;

test.beforeEach(async ({ page }) => {
  await page.route(WORKOS, (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: "<title>AuthKit</title><h1>Sign in</h1>" }),
  );
});

for (const path of ["/console", "/calls", "/driver", "/driver/fleet", "/me", "/admin"]) {
  test(`signed out: ${path} goes to sign-in`, async ({ page }) => {
    await page.goto(path);
    await expect(page).toHaveURL((url) => WORKOS.test(url.href) || url.pathname === "/login");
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
  expect([302, 303, 307]).toContain(res.status());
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
  expect([302, 303, 307]).toContain(res.status());
  expect(res.headers()["location"] ?? "").toMatch(WORKOS);
});
