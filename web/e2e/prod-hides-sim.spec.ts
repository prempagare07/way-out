import { expect, test, type Page } from "@playwright/test";

const API = "http://localhost:8000";

/** A quiet API: empty world, /health says `env`, and every /sim call is recorded and answered 404 (as prod does). */
async function mockApi(page: Page, env: "prod" | "dev") {
  const simCalls: string[] = [];
  await page.routeWebSocket(`${API.replace("http", "ws")}/live`, () => {
    /* connected, nothing happens */
  });
  await page.route(`${API}/**`, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.startsWith("/sim/")) {
      simCalls.push(path);
      return route.fulfill({ status: 404, json: { detail: "Not Found" } });
    }
    const body: unknown =
      path === "/health"
        ? { ok: true, env, version: "test", gitSha: "test" }
        : path === "/hazards"
          ? { hazards: [], closures: [], shelters: [], zones: [] }
          : path === "/hazards/fire"
            ? { fire: null, reason: "No fire scenario yet." }
            : path === "/plans/latest"
              ? { plan: null, assignments: [] }
              : [];
    return route.fulfill({ status: 200, json: body });
  });
  return simCalls;
}

test("prod: the console shows no simulator controls and never calls /sim", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(e.message));
  const simCalls = await mockApi(page, "prod");

  await page.goto("/console");
  await expect(page.getByRole("button", { name: "Solve now" })).toBeVisible();
  await page.waitForLoadState("networkidle");

  await expect(page.getByRole("button", { name: "Seed" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Drive test" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Play evacuation" })).toHaveCount(0);
  expect(simCalls).toEqual([]);
  expect(errors).toEqual([]);
});

test("dev: the console keeps the simulator controls", async ({ page }) => {
  await mockApi(page, "dev");
  await page.goto("/console");
  await expect(page.getByRole("button", { name: "Seed" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Drive test" })).toBeVisible();
});

test("prod: the landing page never calls /sim", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const simCalls = await mockApi(page, "prod");
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.waitForLoadState("networkidle");
  expect(simCalls).toEqual([]);
  expect(errors).toEqual([]);
});

test("dev: a failed /health is asked again, so the sim controls still appear", async ({ page }) => {
  await mockApi(page, "dev");
  let failures = 1;
  await page.route(`${API}/health`, (route) => (failures-- > 0 ? route.abort() : route.fallback()));
  await page.goto("/console");
  await expect(page.getByRole("button", { name: "Seed" })).toBeVisible({ timeout: 20_000 });
});
