import { expect, test } from "@playwright/test";

/**
 * A deploy without the WorkOS settings (a preview, a fresh checkout) must not 500 everywhere: the landing
 * pages serve, and every path that needs sign-in says so with a plain 503. Runs against the dev server
 * started with the WorkOS variables blanked (playwright.config.ts, project no-workos).
 */
const API = "http://localhost:8000";

test("without WorkOS the landing page and /about still serve", async ({ page }) => {
  // AuthKit's provider asks the server for a session and is refused; it treats that as signed out.
  const pageErrors: string[] = [];
  page.on("pageerror", (e) => pageErrors.push(e.message));
  await page.routeWebSocket(`${API.replace("http", "ws")}/live`, () => {});
  await page.route(`${API}/**`, (route) =>
    route.fulfill({ status: 200, json: { ok: true, env: "prod", version: "t", gitSha: "t" } }),
  );
  for (const path of ["/", "/about"]) {
    const res = await page.goto(path);
    expect(res?.status(), path).toBe(200);
    expect(new URL(page.url()).pathname).toBe(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  }
  await page.waitForLoadState("networkidle");
  expect(pageErrors).toEqual([]);
});

for (const path of ["/console", "/calls", "/driver", "/driver/fleet", "/me", "/me/drive", "/admin", "/welcome", "/login", "/signup", "/callback"]) {
  test(`without WorkOS ${path} is a plain 503 "Sign-in isn't set up here."`, async ({ request }) => {
    const res = await request.get(path, { maxRedirects: 0 });
    expect(res.status()).toBe(503);
    const body = await res.text();
    expect(body).toContain("Sign-in isn't set up here.");
    expect(body).not.toMatch(/WORKOS|workos|redirect URI|cookie password/i);
  });
}

test("without WorkOS static files are still served", async ({ request }) => {
  for (const path of ["/icon.svg", "/manifest.webmanifest", "/maplibre-gl-worker.mjs"]) {
    const res = await request.get(path, { maxRedirects: 0 });
    expect(res.status(), path).toBe(200);
  }
});
