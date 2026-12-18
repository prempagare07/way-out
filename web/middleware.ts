import { authkitMiddleware } from "@workos-inc/authkit-nextjs";
import { NextResponse, type NextFetchEvent, type NextRequest } from "next/server";

// Every screen needs a session except these. Pages check the role themselves (lib/auth.ts requireRole).
const UNAUTHENTICATED = ["/", "/about", "/login", "/signup", "/callback", "/demo"];
// Without WorkOS settings only these still serve: the landing pages (they need no sign-in or API session).
// /login, /signup and /callback start or finish a sign-in, so they get the 503 like every app screen.
const PUBLIC_WITHOUT_SIGN_IN = new Set(["/", "/about", "/demo"]);

/** What AuthKit can't run without (it throws on every request otherwise). Names only, never values. */
function missingSignInConfig(env: Record<string, string | undefined> = process.env): string[] {
  const missing: string[] = [];
  if (!env.WORKOS_CLIENT_ID) missing.push("WORKOS_CLIENT_ID");
  if ((env.WORKOS_COOKIE_PASSWORD ?? "").length < 32) missing.push("WORKOS_COOKIE_PASSWORD");
  if (!env.NEXT_PUBLIC_WORKOS_REDIRECT_URI) missing.push("NEXT_PUBLIC_WORKOS_REDIRECT_URI");
  return missing;
}

const missing = missingSignInConfig({
  WORKOS_CLIENT_ID: process.env.WORKOS_CLIENT_ID,
  WORKOS_COOKIE_PASSWORD: process.env.WORKOS_COOKIE_PASSWORD,
  // read by name so Next inlines it here as it does for AuthKit
  NEXT_PUBLIC_WORKOS_REDIRECT_URI: process.env.NEXT_PUBLIC_WORKOS_REDIRECT_URI,
});

const authkit = missing.length
  ? null
  : authkitMiddleware({ middlewareAuth: { enabled: true, unauthenticatedPaths: UNAUTHENTICATED } });

const NOT_SET_UP = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Way Out</title></head><body style="font-family:system-ui,sans-serif;background:#090b14;color:#eef0f6;display:grid;place-items:center;min-height:100vh;margin:0"><main style="max-width:32rem;padding:1.5rem"><h1 style="font-size:1.5rem">Sign-in isn't set up here.</h1><p><a href="/" style="color:#9ec5ff">Back to Way Out</a></p></main></body></html>`;

let warned = false;

/**
 * AuthKit when WorkOS is configured. When it isn't (a preview or CI run without the variables), the site
 * still serves its public pages, and every other path answers a plain 503 "Sign-in isn't set up here."
 * instead of AuthKit throwing a 500 on every route.
 */
export default function middleware(request: NextRequest, event: NextFetchEvent) {
  if (authkit) return authkit(request, event);
  if (!warned) {
    warned = true;
    console.warn(`[auth] sign-in is off: ${missing.join(", ")} not set`);
  }
  if (PUBLIC_WITHOUT_SIGN_IN.has(request.nextUrl.pathname)) return NextResponse.next();
  return new NextResponse(NOT_SET_UP, {
    status: 503,
    headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" },
  });
}

export const config = {
  // Not Next's own files, the MapLibre worker or other static files (icons, manifest, fonts).
  matcher: [
    "/((?!_next/static|_next/image|maplibre-gl-worker\\.mjs|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico|webmanifest|txt|xml|woff2?|mjs|map)$).*)",
  ],
};
