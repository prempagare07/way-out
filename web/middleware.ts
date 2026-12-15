import { authkitMiddleware } from "@workos-inc/authkit-nextjs";

// Every screen needs a session except these. Pages check the role themselves (lib/auth.ts requireRole).
export default authkitMiddleware({
  middlewareAuth: {
    enabled: true,
    unauthenticatedPaths: ["/", "/about", "/login", "/signup", "/callback", "/demo"],
  },
});

export const config = {
  // Not Next's own files, the MapLibre worker or other static files (icons, manifest, fonts).
  matcher: [
    "/((?!_next/static|_next/image|maplibre-gl-worker\\.mjs|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico|webmanifest|txt|xml|woff2?|mjs|map)$).*)",
  ],
};
