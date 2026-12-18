import { expect, test } from "@playwright/test";
import { errorText, fieldText, usPhone } from "../components/form";
import { ApiError } from "../lib/api";

// The words a person sees when the API says no (components/form.tsx).

test("a 422 about a field the form marks points at the field", () => {
  const e = new ApiError(422, "phone must be a US number", { phone: "phone must be a US number" });
  expect(errorText(e, "save your household", ["phone"])).toBe("Check the fields marked below.");
  expect(fieldText(e)).toEqual({ phone: "Enter a US phone number with area code, like (480) 555-0100." });
});

test("a 422 about a field the form doesn't show says the API's message", () => {
  const e = new ApiError(422, "language must be en or es", { language: "language must be en or es" });
  expect(errorText(e, "save your household", ["phone"])).toBe("Couldn't save your household: language must be en or es.");
  const plain = new ApiError(422, "that address is outside the warning zone");
  expect(errorText(plain, "save your household", ["phone"])).toContain("outside the warning zone");
});

test("a 429 says how long to wait", () => {
  expect(errorText(new ApiError(429, "too many requests", {}, 1800), "x")).toBe(
    "Too many tries. Wait 30 minutes and try again.",
  );
  expect(errorText(new ApiError(429, "too many requests"), "x")).toBe("Too many tries. Wait a few minutes and try again.");
});

test("US phone numbers are normalised, anything else is sent as typed", () => {
  expect(usPhone("(480) 555-0100")).toBe("+14805550100");
  expect(usPhone("+1 480 555 0100")).toBe("+14805550100");
  expect(usPhone("555-0100")).toBe("555-0100");
});
