import { describe, expect, it } from "vitest";

import { balanceErrorText, looksLikeCode, purchaseProblem } from "./gift-cards";

describe("gift card codes", () => {
  it("accepts codes typed loosely", () => {
    expect(looksLikeCode("ABCD-EFGH-JKMN-PQRS")).toBe(true);
    expect(looksLikeCode("abcd efgh jkmn pqrs")).toBe(true);
    expect(looksLikeCode("ABCD-EFGH-JKMN-PQR")).toBe(false);
    expect(looksLikeCode("ABCD-EFGH-JKMN-PQR0")).toBe(false); // 0 is never used
  });

  it("explains failures", () => {
    expect(balanceErrorText(429, "")).toMatch(/Too many/);
    expect(balanceErrorText(404, "We couldn't find a gift card with that code.")).toBe("We couldn't find a gift card with that code.");
    expect(balanceErrorText(500, "x")).toMatch(/Something/);
  });
});

describe("buying a gift card", () => {
  const shop = { preset_amounts: ["500.00", "1000.00"], allow_custom: true, custom_min: "100.00", custom_max: "10000.00" };
  const ok = { amount: "500.00", name: "Meera", email: "m@example.com", sendOn: "" };
  it("checks the form", () => {
    expect(purchaseProblem(ok, shop, "2026-12-19")).toBeNull();
    expect(purchaseProblem({ ...ok, amount: "750" }, shop, "2026-12-19")).toBeNull();
    expect(purchaseProblem({ ...ok, amount: "50" }, shop, "2026-12-19")).toBe("Choose an amount from ₹100 to ₹10,000.");
    expect(purchaseProblem({ ...ok, amount: "750" }, { ...shop, allow_custom: false }, "2026-12-19")).toBe("Choose one of the amounts shown.");
    expect(purchaseProblem({ ...ok, name: " " }, shop, "2026-12-19")).toBe("Who is it for?");
    expect(purchaseProblem({ ...ok, email: "x" }, shop, "2026-12-19")).toMatch(/email/);
    expect(purchaseProblem({ ...ok, sendOn: "2026-12-01" }, shop, "2026-12-19")).toMatch(/passed/);
  });
});
