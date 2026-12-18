import { refreshSession, withAuth } from "@workos-inc/authkit-nextjs";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { NextRequest } from "next/server";
import { API_URL } from "@/lib/api";
import { isRole, landingFor, SIGNUP_COOKIE } from "@/lib/roles";
import { safeNextPath } from "@/lib/safe-path";

/**
 * Shown instead of a redirect loop when joining fails. Plain HTML: the app's pages need a role.
 * "Try again" keeps where they were going (`next`, already checked by safeNextPath).
 */
function problem(message: string, status: number, next: string | null) {
  const retry = next ? `/welcome?next=${encodeURIComponent(next)}` : "/welcome";
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Sign-in didn't finish · Way Out</title>
<style>body{margin:0;min-height:100dvh;display:grid;place-items:center;font:16px/1.5 system-ui,sans-serif;background:#090b14;color:#eceef6}main{max-width:28rem;padding:2rem}h1{font-size:1.5rem;letter-spacing:-.02em;margin:0 0 .5rem}p{color:#a9aec0;margin:0 0 1.5rem}a{color:#8fa6ff}</style></head>
<body><main><h1>Sign-in didn't finish</h1><p>${message}</p><a href="${retry}">Try again</a> · <a href="/">Way Out home</a></main></body></html>`;
  return new Response(html, { status, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
}

/**
 * Every sign-in ends here: join the Way Out organization (new accounts become residents), scope the session
 * to it so the token carries the role, then go to that role's screen (or back to the page that sent them).
 */
export async function GET(request: NextRequest) {
  const { accessToken } = await withAuth({ ensureSignedIn: true });
  const next = safeNextPath(request.nextUrl.searchParams.get("next"));

  let organizationId: string;
  try {
    const res = await fetch(`${API_URL}/me/join`, {
      method: "POST",
      headers: { Authorization: `Bearer ${accessToken}` },
      cache: "no-store",
    });
    if (res.status === 403) return problem("Your account is switched off. Ask a Way Out admin to turn it back on.", 403, next);
    if (!res.ok) return problem("Way Out couldn't set up your account. Try again in a minute.", 502, next);
    ({ organizationId } = (await res.json()) as { role: string | null; organizationId: string });
  } catch {
    return problem("Way Out's server isn't answering. Try again in a minute.", 503, next);
  }

  // Signed in (checked above), so this never redirects; a WorkOS error becomes a page, not a crash.
  let session: Awaited<ReturnType<typeof refreshSession>>;
  try {
    session = await refreshSession({ organizationId });
  } catch {
    return problem("Way Out couldn't finish signing you in. Try again in a minute.", 502, next);
  }
  const role = isRole(session.role) ? session.role : null;
  if (!role) return problem("Your account has no role in Way Out yet. Ask a Way Out admin.", 403, next);

  const jar = await cookies();
  const intent = jar.get(SIGNUP_COOKIE)?.value;
  jar.delete(SIGNUP_COOKIE);

  if (next) redirect(next); // that page's requireRole sends a wrong role to its own screen
  redirect(role === "resident" && intent === "driver" ? "/me/drive" : landingFor(role));
}
