import { expect, test, type Page } from "@playwright/test";
import { freshSession, watchErrors } from "./session";
import { e2eMissing } from "./users";

/**
 * The signed-in screens (/me, /me/drive, /admin, /console/drivers) at phone and desktop widths. Runs in the
 * `roles` project (`pnpm test:e2e:roles`): each block signs in for itself (e2e/session.ts, real WorkOS staging),
 * the API on :8000 and the address lookup are mocked with page.route, so no data is written.
 */
const API = "http://localhost:8000";
const WIDTHS = [
  { name: "phone", width: 390, height: 844 },
  { name: "desktop", width: 1440, height: 900 },
];

test.skip(process.env.E2E_ROLES !== "1", "signed-in checks run with `pnpm test:e2e:roles`");
test.skip(e2eMissing().length > 0, "missing E2E_* in web/.env.local");

type Calls = { method: string; path: string; body: unknown }[];

/** Every API path answered from `routes` (by "METHOD /path"), else an empty 200; /live stays quiet. */
async function mockApi(page: Page, routes: Record<string, unknown>): Promise<Calls> {
  const calls: Calls = [];
  await page.routeWebSocket(`${API.replace("http", "ws")}/live`, () => {
    /* connected, nothing happens */
  });
  await page.route(`${API}/**`, async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    calls.push({ method: req.method(), path, body: req.postDataJSON() ?? null });
    const key = `${req.method()} ${path}`;
    const body =
      key in routes
        ? routes[key]
        : path === "/health"
          ? { ok: true, env: "prod", version: "test", gitSha: "test" }
          : path === "/hazards"
            ? { hazards: [], closures: [], shelters: [], zones: [] }
            : null;
    return route.fulfill({ status: 200, json: body });
  });
  // The address lookup (Photon): one US match.
  await page.route(/photon|\/api\/\?q=/, (route) =>
    route.fulfill({
      json: {
        features: [
          {
            geometry: { coordinates: [-111.76, 34.87] },
            properties: {
              countrycode: "US",
              housenumber: "25",
              street: "Oak Creek Rd",
              city: "Sedona",
              state: "Arizona",
              postcode: "86336",
            },
          },
        ],
      },
    }),
  );
  return calls;
}

async function expectNoOverflow(page: Page) {
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over, "no horizontal scroll").toBeLessThanOrEqual(0);
}

/** Every button, link, text input and checkbox row in <main> is at least 48 px tall (and buttons 48 px wide). */
async function expectTapTargets(page: Page) {
  const small = await page.evaluate(() => {
    const els = document.querySelectorAll<HTMLElement>(
      'main button, main a, main input:not([type="checkbox"]):not([type="radio"]), main label:has(input[type="checkbox"]), main label:has(input[type="radio"])',
    );
    return [...els]
      .filter((el) => el.offsetParent !== null)
      .map((el) => ({ el, r: el.getBoundingClientRect() }))
      .filter(({ el, r }) => r.height < 47.5 || (el.tagName === "BUTTON" && r.width < 47.5))
      .map(
        ({ el, r }) =>
          `${el.tagName} "${(el.textContent ?? "").trim().slice(0, 30)}" ${Math.round(r.width)}×${Math.round(r.height)}`,
      );
  });
  expect(small, "tap targets under 48 px").toEqual([]);
}

const ME = {
  userId: "user_1",
  email: "r@example.com",
  role: "resident",
  household: false,
  driverApplication: null,
  vehicleIds: [],
};

for (const w of WIDTHS) {
  test.describe(`${w.name} (${w.width} px)`, () => {
    test.use({ viewport: { width: w.width, height: w.height } });

    test.describe("resident", () => {
      freshSession("resident", `screens-${w.name}-resident`);

      test("/me: save my household sends consent.calls", async ({ page }) => {
        const errors = watchErrors(page);
        const saved = {
          id: "hh_1",
          address: "25 Oak Creek Rd, Sedona, Arizona, 86336",
          location: { coordinates: [-111.76, 34.87] },
          people: 2,
          mobility: ["walker"],
          consent: { calls: true, texts: false, textVersion: "2026-12-v1" },
          reach: "not_called",
          role: "unknown",
        };
        const calls = await mockApi(page, {
          "GET /me": ME,
          "GET /me/household": null,
          "PUT /me/household": saved,
        });
        await page.goto("/me");
        const save = page.getByRole("button", { name: "Save my household" });
        await expect(save).toBeVisible();
        await expectTapTargets(page);
        await expectNoOverflow(page);

        await page.getByRole("combobox", { name: "Home address" }).fill("25 Oak Creek");
        await page.getByRole("option", { name: /25 Oak Creek Rd/ }).click();
        await page.getByRole("button", { name: "More: People who live here" }).click();
        await page.getByRole("button", { name: "More: Uses a walker or cane" }).click();
        await page.getByLabel("Phone number").fill("(928) 555-0100");
        await page.getByLabel("Call me about evacuations").check();
        await save.click();

        await expect(page.getByRole("heading", { name: "You're signed up" })).toBeVisible();
        const put = calls.find((c) => c.method === "PUT" && c.path === "/me/household");
        expect(put?.body).toMatchObject({
          people: 2,
          mobility: ["walker"],
          phone: "+19285550100",
          consent: { calls: true, texts: false },
        });
        await expectNoOverflow(page);
        expect(errors).toEqual([]);
      });

      test("/me: after a reload the ride's status comes from GET /me/household", async ({ page }) => {
        const errors = watchErrors(page);
        const household = {
          id: "hh_1",
          address: "25 Oak Creek Rd, Sedona, Arizona, 86336",
          location: { coordinates: [-111.76, 34.87] },
          people: 2,
          mobility: ["walker"],
          consent: { calls: true, texts: false, textVersion: "2026-12-v1" },
          reach: "reached",
          role: "needs_ride",
          request: { id: "rq_1", status: "en_route", updatedAt: new Date().toISOString() },
        };
        await mockApi(page, { "GET /me": { ...ME, household: true }, "GET /me/household": household });
        await page.goto("/me");
        // /live sends nothing here: the status can only have come from the household's `request`.
        await expect(page.getByText("Your driver is on the way")).toBeVisible();
        await expectNoOverflow(page);
        expect(errors).toEqual([]);
      });

      test("/me/drive: apply to drive", async ({ page }) => {
        const errors = watchErrors(page);
        await mockApi(page, { "GET /me": ME, "GET /me/driver-application": null });
        await page.goto("/me/drive");
        await expect(page.getByRole("button", { name: "Apply to drive" })).toBeVisible();
        await expectTapTargets(page);
        await expectNoOverflow(page);
        expect(errors).toEqual([]);
      });
    });

    test.describe("admin", () => {
      freshSession("admin", `screens-${w.name}-admin`);

      test("/admin: invite is the primary action", async ({ page }) => {
        const errors = watchErrors(page);
        await mockApi(page, {
          "GET /admin/members": [
            {
              userId: "user_a",
              email: "a@example.com",
              firstName: "Ada",
              lastName: "Admin",
              role: "admin",
              status: "active",
            },
          ],
        });
        await page.goto("/admin");
        await expect(page.getByRole("button", { name: "Send invite" })).toBeVisible();
        await expect(page.getByRole("link", { name: /Driver applications/ })).toBeVisible();
        await expectNoOverflow(page);
        expect(errors).toEqual([]);
      });
    });

    test.describe("operator", () => {
      freshSession("operator", `screens-${w.name}-operator`);

      test("/console/drivers: approve calls the approve endpoint", async ({ page }) => {
        const errors = watchErrors(page);
        const app = {
          id: "da_1",
          userId: "user_d",
          name: "Ana Lopez",
          seats: 4,
          wheelchair: true,
          address: "25 Oak Creek Rd, Sedona",
          consent: { calls: true, texts: true },
          status: "pending",
          createdAt: new Date().toISOString(),
        };
        const calls = await mockApi(page, {
          "GET /drivers/applications": { applications: [app], truncated: false },
          "POST /drivers/applications/da_1/approve": { application: { ...app, status: "approved" }, vehicleId: "vh_1" },
        });
        await page.goto("/console/drivers");
        const approve = page.getByRole("button", { name: "Approve" });
        await expect(approve).toBeVisible();
        await expectNoOverflow(page);
        await approve.click();
        await expect(page.getByText(/Approved\. Ana Lopez becomes a driver/)).toBeVisible();
        expect(calls.some((c) => c.method === "POST" && c.path === "/drivers/applications/da_1/approve")).toBe(true);
        expect(errors).toEqual([]);
      });
    });
  });
}
