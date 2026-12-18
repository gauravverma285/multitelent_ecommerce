import { describe, expect, it } from "vitest";

import { approvable, keepSelected, payoutActions, total } from "./payouts-model";

const base = { method: "razorpayx", attempts: 0, provider_payout_id: "" } as const;

describe("payoutActions", () => {
  it("lets staff cancel until a payout was sent", () => {
    expect(payoutActions({ ...base, status: "proposed" })).toEqual(["cancel"]);
    expect(payoutActions({ ...base, status: "approved" })).toEqual(["cancel"]);
  });
  it("offers retry, not cancel, once a send was not confirmed", () => {
    expect(payoutActions({ ...base, status: "approved", attempts: 2 })).toEqual(["retry"]);
  });
  it("checks status of payouts RazorpayX has", () => {
    expect(payoutActions({ ...base, status: "processing", attempts: 1, provider_payout_id: "pout_1" })).toEqual(["refresh"]);
    expect(payoutActions({ ...base, status: "processed", attempts: 1, provider_payout_id: "pout_1" })).toEqual([]);
  });
  it("has nothing for manual payouts", () => {
    expect(payoutActions({ ...base, method: "manual", status: "processed" })).toEqual([]);
  });
});

describe("selection", () => {
  const rows = [
    { id: "a", status: "proposed", amount: "100.50" },
    { id: "b", status: "approved", amount: "200" },
    { id: "c", status: "proposed", amount: "300" },
  ] as const;
  it("selects only proposed payouts and sums them", () => {
    expect(approvable(rows)).toEqual(["a", "c"]);
    expect(keepSelected(["a", "b", "c", "x"], rows)).toEqual(["a", "c"]);
    expect(total(rows, ["a", "c"])).toBe(400.5);
  });
});
