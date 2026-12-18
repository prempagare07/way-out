import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";
import { CONSENT_TEXT_VERSION } from "../components/ConsentFields";

// The web shows the consent wording; the API stamps which version was agreed to. They must name the same one.
test("consent wording version matches the API's", () => {
  const py = readFileSync(path.resolve(__dirname, "../../api/models/account.py"), "utf8");
  const m = /^CONSENT_TEXT_VERSION = "([^"]+)"/m.exec(py);
  expect(m?.[1]).toBe(CONSENT_TEXT_VERSION);
});
