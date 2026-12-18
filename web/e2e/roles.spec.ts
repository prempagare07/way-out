import { expect, test, type Page, type WebSocketRoute } from "@playwright/test";
import { landingFor, type Role } from "../lib/roles";
import { freshSession, jwtExpiryMs, watchErrors } from "./session";
import { e2eMissing } from "./users";

/**
 * Real sign-in per role (WorkOS staging). Runs in the `roles` project (`pnpm test:e2e:roles`), one test at a
 * time: each describe block signs in for itself (e2e/session.ts freshSession; refresh tokens are single-use). The first block talks to the real API on :8000 (pages, redirects and one forbidden call
 * per role). The rest mock the API with page.route, so they write nothing: the operator console checks that
 * used to be in prod-hides-sim.spec.ts, and the error paths that need a signed-in screen.
 */
const API = "http://localhost:8000";
const WS = `${API.replace("http", "ws")}/live`;

test.skip(process.env.E2E_ROLES !== "1", "signed-in checks run with `pnpm test:e2e:roles`");
test.skip(e2eMissing().length > 0, "missing E2E_* in web/.env.local");

/** Per role: a screen it may not open, and an API call it may not make (CONTRACT §2 Access). */
const FORBIDDEN: Record<Role, { page: string; call: { method: string; path: string } }> = {
  admin: { page: "/me", call: { method: "GET", path: "/me/household" } },
  operator: { page: "/admin", call: { method: "GET", path: "/admin/members" } },
  driver: { page: "/console", call: { method: "GET", path: "/requests/open" } },
  resident: { page: "/console", call: { method: "GET", path: "/vehicles" } },
};

for (const role of Object.keys(FORBIDDEN) as Role[]) {
  test.describe(`${role}, real API`, () => {
    freshSession(role, `roles-real-api-${role}`);
    const landing = landingFor(role);
    const { page: forbiddenPage, call } = FORBIDDEN[role];

    test(`signing in lands on ${landing}`, async ({ page }) => {
      // /welcome is where every sign-in ends (join, refresh the session, go to the role's screen).
      await page.goto("/welcome");
      await expect(page).toHaveURL((u) => u.pathname === landing);
    });

    test(`${forbiddenPage} sends a ${role} to ${landing}`, async ({ page }) => {
      await page.goto(forbiddenPage);
      await expect(page).toHaveURL((u) => u.pathname === landing);
    });

    test(`${call.method} ${call.path} is 403 for a ${role}`, async ({ page, request }) => {
      // The session cookie is sealed; take the access token from the app's own first API call.
      const authed = page.waitForRequest((r) => r.url().startsWith(API) && !!r.headers()["authorization"]);
      await page.goto(landing);
      const authorization = (await authed).headers()["authorization"];
      expect(authorization).toMatch(/^Bearer \S+$/);

      const res = await request.fetch(`${API}${call.path}`, { method: call.method, headers: { authorization } });
      expect(res.status()).toBe(403);
    });
  });
}

// ---- Mocked API from here on: the session is real, the API answers are not. ----

type Calls = { method: string; path: string; body: unknown }[];
type Reply = { status?: number; json: unknown };
/** "METHOD /path" → the body (200), or a function that returns status and body when it's asked. */
type Routes = Record<string, unknown | (() => Reply)>;

/** Answer the API from `routes`, else a quiet empty world. /sim calls are 404, as in prod. */
async function mockApi(
  page: Page,
  env: "prod" | "dev",
  routes: Routes = {},
  live: (ws: WebSocketRoute) => void = () => {},
): Promise<Calls> {
  const calls: Calls = [];
  await page.routeWebSocket(WS, live);
  await page.route(`${API}/**`, async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    calls.push({ method: req.method(), path, body: req.postDataJSON() ?? null });
    const key = `${req.method()} ${path}`;
    if (key in routes) {
      const r = routes[key];
      const reply: Reply = typeof r === "function" ? (r as () => Reply)() : { json: r };
      return route.fulfill({ status: reply.status ?? 200, json: reply.json });
    }
    if (path.startsWith("/sim/")) return route.fulfill({ status: 404, json: { detail: "Not Found" } });
    const body: unknown =
      path === "/health"
        ? { ok: true, env, version: "test", gitSha: "test" }
        : path === "/hazards"
          ? { hazards: [], closures: [], shelters: [], zones: [] }
          : path === "/hazards/fire"
            ? { fire: null, reason: "No fire scenario yet." }
            : path === "/plans/latest"
              ? { plan: null, assignments: [] }
              : path === "/ops/control"
                ? { realCalls: false, fireZones: false }
                : path === "/drivers/applications/count"
                  ? { pending: 0 }
                  : path === "/me"
                    ? null
                    : [];
    return route.fulfill({ status: 200, json: body });
  });
  return calls;
}

const count = (calls: Calls, method: string, path: string) =>
  calls.filter((c) => c.method === method && c.path === path).length;

test.describe("operator console (mocked API)", () => {
  freshSession("operator", "roles-operator-console");

  // Moved from prod-hides-sim.spec.ts: the console needs a session now.
  test("prod: the console shows no simulator controls and never calls /sim", async ({ page }) => {
    const errors = watchErrors(page);
    const calls = await mockApi(page, "prod");

    await page.goto("/console");
    await expect(page.getByRole("button", { name: "Solve now" })).toBeVisible();
    await page.waitForLoadState("networkidle");

    await expect(page.getByRole("button", { name: "Seed" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Drive test" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Play evacuation" })).toHaveCount(0);
    expect(calls.filter((c) => c.path.startsWith("/sim/"))).toEqual([]);
    expect(errors).toEqual([]);
  });

  test("the account menu is a disclosure: Escape closes it and puts focus back on its button", async ({ page }) => {
    await mockApi(page, "prod");
    await page.goto("/console");
    const button = page.getByRole("button", { name: /^Account: / });
    await button.click();
    await expect(button).toHaveAttribute("aria-expanded", "true");
    const signOut = page.getByRole("button", { name: "Sign out" });
    await expect(signOut).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await signOut.focus(); // never clicked: that would end this block's session
    await page.keyboard.press("Escape");
    await expect(button).toHaveAttribute("aria-expanded", "false");
    await expect(signOut).toHaveCount(0);
    await expect(button).toBeFocused();
  });

  test("dev: the console keeps the simulator controls", async ({ page }) => {
    await mockApi(page, "dev");
    await page.goto("/console");
    await expect(page.getByRole("button", { name: "Seed" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Drive test" })).toBeVisible();
  });

  test("dev: a failed /health is asked again, so the sim controls still appear", async ({ page }) => {
    await mockApi(page, "dev");
    let failures = 1;
    await page.route(`${API}/health`, (route) => (failures-- > 0 ? route.abort() : route.fallback()));
    await page.goto("/console");
    await expect(page.getByRole("button", { name: "Seed" })).toBeVisible({ timeout: 20_000 });
  });

  test("the call and zone switches say when they couldn't load, and Try again loads them", async ({ page }) => {
    // Fails until Try again (dev mounts effects twice, so count on a flag, not on the first call).
    let down = true;
    await mockApi(page, "prod", {
      "GET /ops/control": () =>
        down ? { status: 500, json: { detail: "boom" } } : { json: { realCalls: true, fireZones: false } },
    });
    await page.goto("/console");
    const alert = page.getByRole("alert").filter({ hasText: /load the call and zone switches/ });
    await expect(alert).toBeVisible();
    // Never a guessed state while it's unknown.
    await expect(page.getByRole("checkbox", { name: /Real phone calls/ })).toHaveCount(0);

    down = false;
    await alert.getByRole("button", { name: "Try again" }).click();
    await expect(alert).toHaveCount(0);
    await expect(page.getByRole("checkbox", { name: /Real phone calls/ })).toBeChecked();
    await expect(page.getByRole("checkbox", { name: /Fire sets zones/ })).not.toBeChecked();
  });

  test("a token renewal reloads state only when the role changed", async ({ page }) => {
    // /live renews a minute before the access token's exp (lib/live.ts sendAuth). Once signed in, the clock is
    // paused and moved exactly past each renewal the app scheduled, so real time (and the real token's exp)
    // can't fire an extra renewal mid-test.
    await page.clock.install();
    // Auth frames on the newest socket (dev mounts effects twice, so an early socket may come and go).
    let auths = 0;
    let tokens: string[] = [];
    const calls = await mockApi(page, "prod", {}, (ws) => {
      let n = 0;
      auths = 0;
      tokens = [];
      ws.onMessage((m) => {
        const frame = JSON.parse(String(m)) as { type?: string; token?: string };
        if (frame.type !== "auth") return;
        auths = ++n;
        tokens.push(frame.token ?? "");
        // Sign-in and the first renewal: operator. The second renewal: the role was changed to admin.
        ws.send(JSON.stringify({ type: "ready", role: n < 3 ? "operator" : "admin" }));
      });
    });
    const reloads = () => count(calls, "GET", "/requests/open");
    /** Run the paused clock just past the renewal scheduled for the latest token (never past the next one:
     * that is scheduled only once the refresh comes back, after this returns). */
    const runToRenewal = async () => {
      const now = await page.evaluate(() => Date.now());
      await page.clock.runFor(Math.max(5_000, jwtExpiryMs(tokens.at(-1)!) - now - 60_000) + 1_000);
    };

    await page.goto("/console");
    await expect(page.getByRole("button", { name: "Solve now" })).toBeVisible();
    await expect.poll(() => auths).toBe(1);
    await expect.poll(reloads).toBeGreaterThan(0);
    await page.waitForLoadState("networkidle");
    await page.clock.pauseAt(new Date((await page.evaluate(() => Date.now())) + 1_000));
    const before = reloads();

    await runToRenewal(); // the first renewal: same role
    await expect.poll(() => auths, { timeout: 15_000 }).toBe(2);
    await page.waitForLoadState("networkidle");
    expect(reloads(), "a same-role renewal doesn't reload").toBe(before);

    await runToRenewal(); // the next renewal: the role changed
    await expect.poll(() => auths, { timeout: 15_000 }).toBe(3);
    await expect.poll(reloads, { message: "a role change reloads state" }).toBeGreaterThan(before);
  });

  test("approve after another operator decided (409): says so and reloads the list", async ({ page }) => {
    const errors = watchErrors(page);
    const app = {
      id: "da_1",
      userId: "user_d",
      name: "Ana Lopez",
      seats: 4,
      wheelchair: false,
      address: "25 Oak Creek Rd, Sedona",
      consent: { calls: true, texts: false },
      status: "pending",
      createdAt: new Date().toISOString(),
    };
    let decidedElsewhere = false;
    const calls = await mockApi(page, "prod", {
      // Pending until our approve finds it already decided; gone from the pending list after that.
      "GET /drivers/applications": () => ({ json: { applications: decidedElsewhere ? [] : [app], truncated: false } }),
      "POST /drivers/applications/da_1/approve": () => {
        decidedElsewhere = true;
        return { status: 409, json: { detail: "already decided" } };
      },
    });

    await page.goto("/console/drivers");
    await expect(page.getByRole("button", { name: "Approve" })).toBeVisible();
    await page.waitForLoadState("networkidle");
    const listed = count(calls, "GET", "/drivers/applications");
    await page.getByRole("button", { name: "Approve" }).click();
    await expect(page.getByText("Another operator already decided this application. The list is up to date.")).toBeVisible();
    await expect.poll(() => count(calls, "GET", "/drivers/applications"), { message: "the list is reloaded" }).toBeGreaterThan(listed);
    await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
    expect(errors.filter((e) => !/409/.test(e))).toEqual([]);
  });
});

test.describe("resident household form (mocked API)", () => {
  freshSession("resident", "roles-resident-form");
  const ME = { userId: "user_1", email: "r@example.com", role: "resident", household: false, driverApplication: null, vehicleIds: [] };

  async function fillAddressAndPhone(page: Page) {
    await page.route(/photon|\/api\/\?q=/, (route) =>
      route.fulfill({
        json: {
          features: [
            {
              geometry: { coordinates: [-111.76, 34.87] },
              properties: { countrycode: "US", housenumber: "25", street: "Oak Creek Rd", city: "Sedona", state: "Arizona", postcode: "86336" },
            },
          ],
        },
      }),
    );
    await page.getByRole("combobox", { name: "Home address" }).fill("25 Oak Creek");
    await page.getByRole("option", { name: /25 Oak Creek Rd/ }).click();
    await page.getByLabel("Phone number").fill("(928) 555-0100");
  }

  test("too many people needing help: focus goes to the help-moving group", async ({ page }) => {
    const calls = await mockApi(page, "prod", { "GET /me": ME, "GET /me/household": null });
    await page.goto("/me");
    await fillAddressAndPhone(page);
    // One person, two needing help.
    await page.getByRole("button", { name: "More: Uses a walker or cane" }).click();
    await page.getByRole("button", { name: "More: Can't get out of bed without help" }).click();
    await page.getByRole("button", { name: "Save my household" }).click();

    const group = page.getByRole("group", { name: "Does anyone need help moving?" });
    await expect(group).toBeFocused();
    await expect(group).toHaveAttribute("aria-invalid", "true");
    await expect(group).toHaveAccessibleDescription(/2 people needing help, but 1 in the household/);
    expect(count(calls, "PUT", "/me/household")).toBe(0);
  });

  test("the API rejects the number of people (422): focus goes to that stepper", async ({ page }) => {
    await mockApi(page, "prod", {
      "GET /me": ME,
      "GET /me/household": null,
      "PUT /me/household": () => ({
        status: 422,
        json: { detail: [{ loc: ["body", "people"], msg: "Input should be less than or equal to 30", type: "less_than_equal" }] },
      }),
    });
    await page.goto("/me");
    await fillAddressAndPhone(page);
    await page.getByRole("button", { name: "Save my household" }).click();

    const people = page.getByRole("spinbutton", { name: "People who live here" });
    await expect(people).toBeFocused();
    await expect(people).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByRole("alert").filter({ hasText: "Check the fields marked below." })).toBeVisible();
  });
});
