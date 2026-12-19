import { describe, expect, it } from "vitest";

import { EMPTY_ISSUE, adjustProblem, issueBody, issueProblem, rulesBody, rulesProblem, rupees, sendText, toRulesForm } from "./gift-cards-model";

const today = "2026-12-18";

describe("gift cards model", () => {
  it("formats rupees", () => {
    expect(rupees("1500")).toBe("₹1,500.00");
    expect(rupees(150000.5)).toBe("₹1,50,000.50");
  });

  it("checks the issue form", () => {
    expect(issueProblem({ ...EMPTY_ISSUE, amount: "0" }, today)).toMatch(/₹1 to/);
    expect(issueProblem({ ...EMPTY_ISSUE, amount: "500", recipient_email: "nope" }, today)).toMatch(/valid/);
    expect(issueProblem({ ...EMPTY_ISSUE, amount: "500", send_on: "2026-12-25" }, today)).toMatch(/needs the recipient/);
    expect(issueProblem({ ...EMPTY_ISSUE, amount: "500", recipient_email: "a@b.in", send_on: "2026-12-01" }, today)).toMatch(/passed/);
    expect(issueProblem({ ...EMPTY_ISSUE, amount: "500", recipient_email: "a@b.in" }, today)).toBeNull();
  });

  it("builds the body and says what happens to the email", () => {
    const f = { ...EMPTY_ISSUE, amount: " 500 ", recipient_email: "a@b.in", send_on: "2026-12-25" };
    expect(issueBody(f, today)).toEqual({ amount: "500", recipient_email: "a@b.in", send_at: "2026-12-25" });
    expect(issueBody({ ...f, send_on: today }, today)).toEqual({ amount: "500", recipient_email: "a@b.in" });
    expect(sendText(f, today)).toBe("It will be emailed to a@b.in on 2026-12-25.");
    expect(sendText({ ...f, send_on: "" }, today)).toBe("It has been emailed to a@b.in.");
    expect(sendText(EMPTY_ISSUE, today)).toMatch(/No email/);
  });

  it("checks adjustments", () => {
    expect(adjustProblem("0", "x", 100)).toMatch(/Enter an amount/);
    expect(adjustProblem("10", " ", 100)).toBe("Give a reason.");
    expect(adjustProblem("-150", "x", 100)).toBe("The card has only ₹100.00.");
    expect(adjustProblem("-50", "x", 100)).toBeNull();
  });
});

describe("gift card rules", () => {
  const s = { validity_months: 12, sell_online: false, preset_amounts: ["500.00", "1000.00"], allow_custom: true, custom_min: "100.00", custom_max: "10000.00" };
  it("round-trips the form", () => {
    const f = toRulesForm(s);
    expect(f.preset_amounts).toBe("500, 1000");
    expect(rulesBody({ ...f, sell_online: true })).toEqual({ validity_months: 12, sell_online: true, preset_amounts: ["500", "1000"], allow_custom: true, custom_min: "100", custom_max: "10000" });
  });
  it("checks the rules", () => {
    const f = toRulesForm(s);
    expect(rulesProblem({ ...f, preset_amounts: "500, abc" })).toMatch(/up to 6/);
    expect(rulesProblem({ ...f, custom_min: "500", custom_max: "100" })).toMatch(/at least/);
    expect(rulesProblem({ ...f, sell_online: true, preset_amounts: "", allow_custom: false })).toMatch(/at least one/);
    expect(rulesProblem(f)).toBeNull();
  });
});
