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
