import { describe, expect, it } from "vitest";

import { earnText, pointsFor } from "./loyalty";

describe("loyalty hints", () => {
  it("rounds down like the server", () => {
    expect(pointsFor("250.00", "2.00")).toBe(5);
    expect(pointsFor(1000, "1.1")).toBe(11);
    expect(pointsFor("49.99", "2")).toBe(0);
    expect(pointsFor("abc", "2")).toBe(0);
  });

  it("words the hint", () => {
    expect(earnText(0)).toBeNull();
    expect(earnText(1)).toBe("Earn 1 point");
    expect(earnText(1500)).toBe("Earn 1,500 points");
  });
});
