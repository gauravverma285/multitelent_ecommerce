import { describe, expect, it } from "vitest";

import { changed, explain, refuseProblem, rewardText, toForm } from "./referrals-model";

const base = toForm({
  friend_reward: "percent",
  friend_reward_value: "10.00",
  friend_min_order: "500.00",
  referrer_reward: "amount",
  referrer_reward_value: "100.00",
  min_order_value: "500.00",
  monthly_cap: 10,
  coupon_days: 60,
  review_required: false,
});

describe("referrals model", () => {
  it("describes rewards", () => {
    expect(rewardText("percent", "10.00")).toBe("10% off");
    expect(rewardText("amount", "1500")).toBe("₹1,500 off");
    expect(rewardText("points", "50.00")).toBe("50 loyalty points");
    expect(rewardText("none", "10")).toBe("");
    expect(rewardText("amount", "abc")).toBe("");
  });

  it("explains the settings", () => {
    expect(explain(base)).toBe(
      "An invited friend gets 10% off their first order of ₹500 or more. The customer who invited them gets ₹100 off once that friend's first order (at least ₹500 of items) has passed the return window. At most 10 rewards a month per customer.",
    );
    const points = { ...base, friend_reward: "points" as const, friend_reward_value: "50", review_required: true, monthly_cap: "1" };
    expect(explain(points)).toContain("gets 50 loyalty points when they verify their email");
    expect(explain(points)).toContain("after staff approve it");
    expect(explain(points)).toContain("At most 1 reward a month");
    expect(explain({ ...base, friend_reward: "none", referrer_reward: "none" })).toBe(
      "Invited friends get nothing. The customer who invites gets nothing. At most 10 rewards a month per customer.",
    );
  });

  it("sends only changed fields", () => {
    expect(changed(base, base)).toEqual({});
    expect(changed(base, { ...base, monthly_cap: " 5 ", review_required: true })).toEqual({ monthly_cap: "5", review_required: true });
  });

  it("needs a reason to refuse", () => {
    expect(refuseProblem("  ")).toMatch(/reason/);
    expect(refuseProblem("Same family")).toBeNull();
  });
});
