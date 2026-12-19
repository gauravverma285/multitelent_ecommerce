import { describe, expect, it } from "vitest";

import { codeFromCookie, normalizeCode, refCookie, shareLinks } from "./referrals";

describe("referral codes", () => {
  it("tidies codes typed loosely", () => {
    expect(normalizeCode("abcd-efgh")).toBe("ABCDEFGH");
    expect(normalizeCode(" 5r6g xynw ")).toBe("5R6GXYNW");
    expect(normalizeCode("ABCDEFG")).toBe("");
    expect(normalizeCode("ABCDEFG0")).toBe(""); // 0 is never used
    expect(normalizeCode("<script>")).toBe("");
    expect(normalizeCode(null)).toBe("");
  });

  it("reads and writes the cookie", () => {
    expect(codeFromCookie("a=1; ref=ABCDEFGH; b=2")).toBe("ABCDEFGH");
    expect(codeFromCookie("ref=bad")).toBe("");
    expect(codeFromCookie("")).toBe("");
    expect(refCookie("ABCDEFGH", true)).toBe("ref=ABCDEFGH; Path=/; Max-Age=2592000; SameSite=Lax; Secure");
    expect(refCookie("ABCDEFGH", false)).not.toContain("Secure");
  });

  it("builds share links", () => {
    const s = shareLinks("https://shop.test/r/ABCDEFGH", "Asha's Shop", "10% off your first order");
    expect(s.text).toBe("Join me at Asha's Shop: you get 10% off your first order. https://shop.test/r/ABCDEFGH");
    expect(s.whatsapp).toBe(`https://wa.me/?text=${encodeURIComponent(s.text)}`);
    expect(s.email.startsWith("mailto:?subject=An%20invitation%20to%20Asha's%20Shop&body=")).toBe(true);
    expect(shareLinks("https://x/r/A", "X", "").text).toBe("Join me at X: https://x/r/A");
  });
});
