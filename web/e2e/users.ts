/** The WorkOS staging test users for the signed-in projects (values come from web/.env.local). */
import type { Role } from "../lib/roles";

export const E2E_VARS = [
  "E2E_ADMIN_EMAIL",
  "E2E_OPERATOR_EMAIL",
  "E2E_DRIVER_EMAIL",
  "E2E_RESIDENT_EMAIL",
  "E2E_PASSWORD",
] as const;

export const e2eMissing = () => E2E_VARS.filter((v) => !process.env[v]);

export const E2E_USERS: { role: Role; emailVar: (typeof E2E_VARS)[number] }[] = [
  { role: "admin", emailVar: "E2E_ADMIN_EMAIL" },
  { role: "operator", emailVar: "E2E_OPERATOR_EMAIL" },
  { role: "driver", emailVar: "E2E_DRIVER_EMAIL" },
  { role: "resident", emailVar: "E2E_RESIDENT_EMAIL" },
];

/** storageState file for a role (gitignored). */
export const authFile = (role: Role) => `e2e/.auth/${role}.json`;
