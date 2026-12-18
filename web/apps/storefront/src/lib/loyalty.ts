/** Loyalty points hints (Phase 14). Display only: the server decides the points an order earns. */

/** Points earned on `amount` rupees of items, rounded down like the server. */
export function pointsFor(amount: number | string, pointsPer100: number | string): number {
  const a = Number(amount);
  const rate = Number(pointsPer100);
  if (!Number.isFinite(a) || !Number.isFinite(rate) || a <= 0 || rate <= 0) return 0;
  return Math.floor((Math.round(a * 100) * Math.round(rate * 100)) / 1_000_000);
}

export function earnText(points: number): string | null {
  if (points <= 0) return null;
  return `Earn ${points.toLocaleString("en-IN")} point${points === 1 ? "" : "s"}`;
}

/** The coupon part and the points part of a server-computed discount (display only). */
export function splitDiscount(discountTotal: string | number, pointsDiscount: string | number | null | undefined) {
  const total = Number(discountTotal) || 0;
  const points = Math.min(total, Math.max(0, Number(pointsDiscount) || 0));
  return { coupon: Math.round((total - points) * 100) / 100, points };
}

/** The checkbox label for spending points, e.g. "Use 250 points (₹250.00 off)". */
export function pointsChoiceLabel(points: number, off: string): string {
  return `Use ${points.toLocaleString("en-IN")} point${points === 1 ? "" : "s"} (${off} off)`;
}
