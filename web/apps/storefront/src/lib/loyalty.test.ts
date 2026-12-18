import { describe, expect, it } from "vitest";

import { earnText, pointsFor, splitDiscount, pointsChoiceLabel } from "./loyalty";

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

describe("points at checkout", () => {
  it("splits the discount", () => {
    expect(splitDiscount("499.00", "449.00")).toEqual({ coupon: 50, points: 449 });
    expect(splitDiscount("50.00", "0.00")).toEqual({ coupon: 50, points: 0 });
    expect(splitDiscount("10", undefined)).toEqual({ coupon: 10, points: 0 });
    expect(splitDiscount("10", "30")).toEqual({ coupon: 0, points: 10 });
  });

  it("labels the choice", () => {
    expect(pointsChoiceLabel(250, "₹250.00")).toBe("Use 250 points (₹250.00 off)");
    expect(pointsChoiceLabel(1, "₹1.00")).toBe("Use 1 point (₹1.00 off)");
  });
});
