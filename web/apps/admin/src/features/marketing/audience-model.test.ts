import { describe, expect, it } from "vitest";

import { describeRule, newRule, ruleErrors, splitPlaces } from "./audience-model";

describe("audience model", () => {
  it("describes rules", () => {
    expect(describeRule(newRule("orders_count"))).toBe("At least 1 order");
    expect(describeRule({ rule: "orders_count", op: "lte", value: "3" })).toBe("At most 3 orders");
    expect(describeRule({ rule: "total_spent", op: "gte", value: "1500" })).toBe("Spent at least ₹1,500");
    expect(describeRule({ rule: "last_order", op: "not_within", days: 1 })).toBe("No order in the last 1 day");
    expect(describeRule(newRule("last_order"))).toBe("Ordered in the last 90 days");
    expect(describeRule({ rule: "bought", product_ids: ["p"], category_ids: ["c"] }, { p: "Mug", c: "Kitchen" })).toBe("Bought Mug or Kitchen");
    expect(describeRule(newRule("bought"))).toBe("Bought (choose a product or category)");
    expect(describeRule({ rule: "location", field: "state", values: ["Goa", "Kerala"] })).toBe("State is Goa or Kerala");
    expect(describeRule({ rule: "points", has: false })).toBe("Has no loyalty points");
    expect(describeRule(newRule("signed_up"))).toBe("Signed up in the last 30 days");
    expect(describeRule({ rule: "consent", channel: "whatsapp" })).toBe("Agreed to offers on WhatsApp");
  });

  it("splits places and picks rule errors", () => {
    expect(splitPlaces("Pune, Mumbai ,,")).toEqual(["Pune", "Mumbai"]);
    const fields = { "rules.0.op": "Choose.", "rules.1": "Choose a rule.", "rules.10.days": "x", name: "y" };
    expect(ruleErrors(fields, 0)).toEqual(["Choose."]);
    expect(ruleErrors(fields, 1)).toEqual(["Choose a rule."]);
  });
});
