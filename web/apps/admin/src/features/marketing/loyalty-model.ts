/** Pure helpers for the Loyalty points screen (unit tested). Money is never decided here: these
 * only explain the store's own settings back to staff. */

export type LoyaltyForm = {
  points_per_100: string;
  first_order_bonus: string;
  signup_bonus: string;
  point_value: string;
  min_redeem_points: string;
  max_redeem_percent: string;
  expiry_months: string;
};

export const LOYALTY_FIELDS: (keyof LoyaltyForm)[] = [
  "points_per_100",
  "first_order_bonus",
  "signup_bonus",
  "point_value",
  "min_redeem_points",
  "max_redeem_percent",
  "expiry_months",
];

export function toForm(s: Record<keyof LoyaltyForm, string | number>): LoyaltyForm {
  return Object.fromEntries(LOYALTY_FIELDS.map((k) => [k, String(s[k])])) as LoyaltyForm;
}

/** Only the fields that changed (so saving one field never rewrites the others). */
export function changed(initial: LoyaltyForm, form: LoyaltyForm): Partial<LoyaltyForm> {
  const out: Partial<LoyaltyForm> = {};
  for (const k of LOYALTY_FIELDS) {
    if (form[k].trim() !== initial[k].trim()) out[k] = form[k].trim();
  }
  return out;
}

/** Points a customer would earn on `amount` rupees of items (rounded down, as the server does). */
export function pointsFor(amount: number, pointsPer100: string): number {
  const rate = Number(pointsPer100);
  if (!Number.isFinite(rate) || rate <= 0 || !Number.isFinite(amount) || amount <= 0) return 0;
  // Work in paise to avoid floating-point drift (e.g. 1.1 x 1000 / 100).
  return Math.floor((Math.round(amount * 100) * Math.round(rate * 100)) / 1_000_000);
}

/** A sentence for staff: what the current settings mean for a ₹1,000 order. */
export function explain(form: LoyaltyForm): string {
  const pts = pointsFor(1000, form.points_per_100);
  const value = Number(form.point_value);
  if (!pts || !Number.isFinite(value) || value <= 0) return "Customers earn no points with these settings.";
  const back = (pts * value).toFixed(2).replace(/\.00$/, "");
  const pct = ((pts * value) / 1000) * 100;
  const months = Number(form.expiry_months);
  const expiry = months > 0 ? ` Points expire ${months} month${months === 1 ? "" : "s"} after they are added.` : " Points never expire.";
  return `A ₹1,000 order earns ${pts} points, worth ₹${back} later (${pct.toFixed(pct < 1 ? 2 : 1).replace(/\.0+$/, "")}% back).${expiry}`;
}

/** Client-side check before sending an adjustment; the server checks again. */
export function adjustProblem(points: string, note: string, balance: number): string | null {
  const n = Number(points);
  if (!/^-?\d+$/.test(points.trim()) || n === 0) return "Enter a whole number of points other than 0 (negative to remove).";
  if (n < 0 && -n > balance) return `The customer has only ${balance} points.`;
  if (!note.trim()) return "Give a reason; the customer sees it in their history.";
  return null;
}
