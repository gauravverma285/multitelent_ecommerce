/** Pure helpers for Marketing → Audience (unit tested). The server validates and counts;
 * these only build and describe rules for the editor. */

export type RuleKind = "orders_count" | "total_spent" | "last_order" | "bought" | "location" | "points" | "signed_up" | "consent";

export type Rule = {
  rule: RuleKind;
  op?: string;
  value?: string;
  days?: number;
  product_ids?: string[];
  category_ids?: string[];
  field?: string;
  values?: string[];
  has?: boolean;
  channel?: "email" | "whatsapp";
};

export const RULE_LABELS: Record<RuleKind, string> = {
  orders_count: "Number of orders",
  total_spent: "Total spent",
  last_order: "Last order",
  bought: "Bought a product or category",
  location: "City or state",
  points: "Loyalty points",
  signed_up: "Signed up",
  consent: "Agreed to offers",
};

/** A new rule of a kind, with sensible starting values. */
export function newRule(kind: RuleKind): Rule {
  switch (kind) {
    case "orders_count": return { rule: kind, op: "gte", value: "1" };
    case "total_spent": return { rule: kind, op: "gte", value: "1000" };
    case "last_order": return { rule: kind, op: "within", days: 90 };
    case "bought": return { rule: kind, product_ids: [], category_ids: [] };
    case "location": return { rule: kind, field: "city", values: [] };
    case "points": return { rule: kind, has: true };
    case "signed_up": return { rule: kind, days: 30 };
    case "consent": return { rule: kind, channel: "email" };
  }
}

const rupees = (v: string | undefined) => `₹${Number(v ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** One line describing a rule, e.g. "At least 2 orders". */
export function describeRule(r: Rule, names: Record<string, string> = {}): string {
  switch (r.rule) {
    case "orders_count": return `${r.op === "lte" ? "At most" : "At least"} ${plural(Number(r.value ?? 0), "order")}`;
    case "total_spent": return `Spent ${r.op === "lte" ? "at most" : "at least"} ${rupees(r.value)}`;
    case "last_order": return r.op === "not_within" ? `No order in the last ${plural(r.days ?? 0, "day")}` : `Ordered in the last ${plural(r.days ?? 0, "day")}`;
    case "bought": {
      const items = [...(r.product_ids ?? []), ...(r.category_ids ?? [])].map((id) => names[id] ?? "…");
      return items.length ? `Bought ${items.join(" or ")}` : "Bought (choose a product or category)";
    }
    case "location": return `${r.field === "state" ? "State" : "City"} is ${(r.values ?? []).join(" or ") || "…"}`;
    case "points": return r.has ? "Has loyalty points" : "Has no loyalty points";
    case "signed_up": return `Signed up in the last ${plural(r.days ?? 0, "day")}`;
    case "consent": return r.channel === "whatsapp" ? "Agreed to offers on WhatsApp" : "Agreed to offers by email";
  }
}

/** "Pune, Mumbai ,," -> ["Pune", "Mumbai"]. */
export function splitPlaces(text: string): string[] {
  return text.split(",").map((s) => s.trim()).filter(Boolean);
}

/** Field errors from the server are keyed "rules.N.field"; this picks out rule N's. */
export function ruleErrors(fields: Record<string, string>, index: number): string[] {
  const prefix = `rules.${index}`;
  return Object.entries(fields).filter(([k]) => k === prefix || k.startsWith(`${prefix}.`)).map(([, v]) => v);
}
