import { describe, expect, it } from "vitest";

import { balanceErrorText, looksLikeCode } from "./gift-cards";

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
