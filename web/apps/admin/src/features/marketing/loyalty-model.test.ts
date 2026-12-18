import { describe, expect, it } from "vitest";

import { adjustProblem, changed, explain, pointsFor, toForm } from "./loyalty-model";

const base = toForm({
  points_per_100: "1.00",
  first_order_bonus: 0,
  signup_bonus: 0,
  point_value: "1.00",
  min_redeem_points: 100,
  max_redeem_percent: 50,
  expiry_months: 12,
});

describe("loyalty model", () => {
  it("rounds points down like the server", () => {
    expect(pointsFor(272.72, "2")).toBe(5);
    expect(pointsFor(1000, "1.1")).toBe(11);
    expect(pointsFor(99.99, "1")).toBe(0);
    expect(pointsFor(500, "0")).toBe(0);
    expect(pointsFor(-5, "2")).toBe(0);
  });

  it("sends only changed fields", () => {
    expect(changed(base, { ...base })).toEqual({});
    expect(changed(base, { ...base, point_value: " 0.50 ", expiry_months: "0" })).toEqual({
      point_value: "0.50",
      expiry_months: "0",
    });
  });

  it("explains the settings", () => {
    expect(explain(base)).toBe(
      "A ₹1,000 order earns 10 points, worth ₹10 later (1% back). Points expire 12 months after they are added.",
    );
    expect(explain({ ...base, point_value: "0.25", expiry_months: "0" })).toBe(
      "A ₹1,000 order earns 10 points, worth ₹2.50 later (0.25% back). Points never expire.",
    );
    expect(explain({ ...base, points_per_100: "0" })).toBe("Customers earn no points with these settings.");
  });

  it("checks adjustments", () => {
    expect(adjustProblem("0", "x", 10)).toMatch(/other than 0/);
    expect(adjustProblem("1.5", "x", 10)).toMatch(/whole number/);
    expect(adjustProblem("-11", "x", 10)).toBe("The customer has only 10 points.");
    expect(adjustProblem("5", " ", 10)).toMatch(/reason/);
    expect(adjustProblem("-10", "Shop credit", 10)).toBeNull();
  });
});
