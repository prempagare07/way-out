/** Server-only helpers for pages and route handlers: who is signed in, and is this their screen. */
import { withAuth } from "@workos-inc/authkit-nextjs";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { isRole, landingFor, type Role } from "@/lib/roles";

export { landingFor, type Role } from "@/lib/roles";

/** The path being rendered (the AuthKit middleware passes the request URL along). */
async function currentPath(): Promise<string> {
  const url = (await headers()).get("x-url");
  if (!url) return "/";
  const u = new URL(url);
  return u.pathname + u.search;
}

/**
 * Signed in with one of `roles`, or off this page: signed out → AuthKit; no role yet (never joined, or the
 * session predates joining) → /welcome, which joins and comes back; another role → that role's own screen.
 * Never a 403 page.
 */
export async function requireRole(...roles: Role[]) {
  const auth = await withAuth({ ensureSignedIn: true });
  const role = isRole(auth.role) ? auth.role : null;
  if (!role) redirect(`/welcome?next=${encodeURIComponent(await currentPath())}`);
  if (!roles.includes(role)) redirect(landingFor(role));
  return { ...auth, role };
}
