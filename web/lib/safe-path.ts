/**
 * A place on this site to send someone back to after sign-in, or null. Refuses anything that could leave the
 * origin: control characters (browsers strip tabs and newlines, so "/\t/evil.com" becomes "//evil.com"),
 * backslashes, protocol-relative and absolute URLs. Also refuses the sign-in routes themselves (no loops).
 */
const BASE = "https://app.invalid";
const NO_RETURN = ["/welcome", "/callback", "/login", "/signup"];

export function safeNextPath(raw: string | null | undefined): string | null {
  if (!raw || !raw.startsWith("/") || /[\u0000-\u001f\u007f\\]/.test(raw)) return null;
  let url: URL;
  try {
    url = new URL(raw, BASE);
  } catch {
    return null;
  }
  if (url.origin !== BASE) return null;
  const path = url.pathname;
  if (path.startsWith("//")) return null; // "/%2F/x" stays same-origin, but don't hand on a "//" path
  if (NO_RETURN.some((p) => path === p || path.startsWith(`${p}/`))) return null;
  return path + url.search + url.hash;
}
