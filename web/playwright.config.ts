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
//  - chromium: the API is mocked per test (page.route), so no API or database is needed. Port 3100. Needs
//    WorkOS settings (any values: CI uses placeholders) because the middleware builds the sign-in redirect;
//    nothing is sent to WorkOS.
//  - no-workos: the same app with the WorkOS settings blanked (port 3101): public pages serve, every other
//    path is a 503 "Sign-in isn't set up here." (web/middleware.ts).
//  - setup + roles: real sign-in through WorkOS staging (hosted AuthKit) and the local API on :8000. Port 3000,
//    the only redirect URI registered in staging. Only through `pnpm test:e2e:roles` (E2E_ROLES=1), and they
//    skip when an E2E_* variable is missing. `pnpm test:e2e` never needs staging or an API.
const PORT = 3100;
const NO_WORKOS_PORT = 3101;
const AUTH_PORT = 3000;
const roles = process.env.E2E_ROLES === "1";
const missing = e2eMissing();
if (roles && missing.length) {
  console.log(`[e2e] setup and roles projects skip: missing ${missing.join(", ")} (see web/.env.local; vars: ${E2E_VARS.join(", ")})`);
}

// E2E_SERVER=start: serve an existing production build (`pnpm build` first) instead of the dev server. CI's roles job
// uses it: a cold dev server compiling pages on demand sometimes fails a page outright (Next's own invariant errors).
const prodServer = process.env.E2E_SERVER === "start";
const server = (port: number, distDir: string, extraEnv: Record<string, string> = {}) => ({
  command: prodServer ? `pnpm start --port ${port}` : `pnpm dev --port ${port}`,
  url: `http://localhost:${port}`,
  reuseExistingServer: true,
  timeout: 120_000,
  // Each server builds into its own folder, so two dev servers don't overwrite each other's output.
  env: { NEXT_PUBLIC_API_URL: "http://localhost:8000", NEXT_DIST_DIR: distDir, ...extraEnv },
});
// An empty value beats web/.env.local (Next keeps what the process already has), so this server has no WorkOS.
const NO_WORKOS = { WORKOS_CLIENT_ID: "", WORKOS_API_KEY: "", WORKOS_COOKIE_PASSWORD: "", NEXT_PUBLIC_WORKOS_REDIRECT_URI: "" };

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  projects: [
    {
      name: "chromium",
      testIgnore: [/roles\.setup\.ts/, /roles\.spec\.ts/, /screens\.spec\.ts/, /no-workos\.spec\.ts/],
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${PORT}` },
    },
    {
      name: "no-workos",
      testMatch: /no-workos\.spec\.ts/,
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${NO_WORKOS_PORT}` },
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
      // One at a time: each block signs in afresh and passes its rotated session from test to test
      // (e2e/session.ts); parallel workers would race WorkOS's single-use refresh tokens.
      workers: 1,
      fullyParallel: false,
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${AUTH_PORT}` },
    },
  ],
  webServer: roles
    ? missing.length
      ? []
      : [server(AUTH_PORT, ".next")]
    : [server(PORT, ".next-e2e"), server(NO_WORKOS_PORT, ".next-e2e-noauth", NO_WORKOS)],
});
