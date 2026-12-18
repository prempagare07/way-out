/** Roles in the "Way Out" organization (WorkOS role slugs) and the screen each one starts on. */
export type Role = "admin" | "operator" | "driver" | "resident";

export const ROLES: readonly Role[] = ["admin", "operator", "driver", "resident"];

export const isRole = (r: unknown): r is Role => typeof r === "string" && (ROLES as readonly string[]).includes(r);

export function landingFor(role: Role): string {
  switch (role) {
    case "admin":
      return "/admin";
    case "operator":
      return "/console";
    case "driver":
      return "/driver";
    case "resident":
      return "/me";
  }
}

/** Set by /signup?as=…, read and cleared by /welcome. */
export const SIGNUP_COOKIE = "wo_signup_as";
