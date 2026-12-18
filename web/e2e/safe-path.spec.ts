import { expect, test } from "@playwright/test";
import { safeNextPath } from "../lib/safe-path";

// /welcome?next=… must never send anyone off this site (open redirect), nor back into sign-in.
test("safeNextPath keeps same-site paths", () => {
  expect(safeNextPath("/console?x=1")).toBe("/console?x=1");
  expect(safeNextPath("/driver?v=veh_1#top")).toBe("/driver?v=veh_1#top");
});

test("safeNextPath refuses anything that could leave the origin", () => {
  for (const raw of ["/\t/evil.com", "/\n/evil.com", "/\\evil.com", "//evil.com", "https://evil.com", "evil.com", "", null]) {
    expect(safeNextPath(raw), JSON.stringify(raw)).toBeNull();
  }
});

test("safeNextPath: an encoded tab stays an encoded same-site path, or is refused", () => {
  const out = safeNextPath("/%09/evil.com");
  if (out !== null) {
    expect(out.startsWith("/")).toBe(true);
    expect(out.startsWith("//")).toBe(false);
    expect(new URL(out, "https://wayout.test").origin).toBe("https://wayout.test");
  }
});

test("safeNextPath refuses the sign-in routes (no loops)", () => {
  for (const raw of ["/welcome", "/welcome?next=/console", "/callback?code=x", "/login", "/signup?as=driver"]) {
    expect(safeNextPath(raw), raw).toBeNull();
  }
});
