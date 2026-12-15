import path from "node:path";
import { defineConfig, devices } from "@playwright/test";
import { E2E_VARS, e2eMissing } from "./e2e/users";

// The staging test users (E2E_*) live in web/.env.local. Load them into this process; never print them.
const envFile = path.resolve(__dirname, ".env.local");
try {
  process.loadEnvFile(envFile);
} catch {
  /* no .env.local: the signed-in projects skip */
}

// Browser checks for the web app.
//  - chromium: the API is mocked per test (page.route), so no API, database or WorkOS is needed. Port 3100.
//  - setup + roles: real sign-in through WorkOS staging (hosted AuthKit) and the local API on :8000. Port 3000,
//    the only redirect URI registered in staging. Only through `pnpm test:e2e:roles` (E2E_ROLES=1), and they
//    skip when an E2E_* variable is missing. `pnpm test:e2e` never needs staging or an API.
const PORT = 3100;
const AUTH_PORT = 3000;
const roles = process.env.E2E_ROLES === "1";
const missing = e2eMissing();
if (roles && missing.length) {
  console.log(`[e2e] setup and roles projects skip: missing ${missing.join(", ")} (see web/.env.local; vars: ${E2E_VARS.join(", ")})`);
}

const server = (port: number, distDir: string) => ({
  command: `pnpm dev --port ${port}`,
  url: `http://localhost:${port}`,
  reuseExistingServer: true,
  timeout: 120_000,
  // Each server builds into its own folder, so two dev servers don't overwrite each other's output.
  env: { NEXT_PUBLIC_API_URL: "http://localhost:8000", NEXT_DIST_DIR: distDir },
});

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  projects: [
    {
      name: "chromium",
      testIgnore: [/roles\.setup\.ts/, /roles\.spec\.ts/, /screens\.spec\.ts/],
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${PORT}` },
    },
    {
      name: "setup",
      testMatch: /roles\.setup\.ts/,
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${AUTH_PORT}` },
    },
    {
      name: "roles",
      testMatch: /(roles|screens)\.spec\.ts/,
      dependencies: ["setup"],
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${AUTH_PORT}` },
    },
  ],
  webServer: roles ? (missing.length ? [] : [server(AUTH_PORT, ".next")]) : [server(PORT, ".next-e2e")],
});
