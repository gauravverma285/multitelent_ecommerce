const isoDay = (d: Date) => d.toISOString().slice(0, 10);

/** Default range for "Fetch now": the seven days up to yesterday (UTC dates). */
export function defaultRange(today: Date): { start: string; end: string } {
  const end = new Date(today);
  end.setUTCDate(end.getUTCDate() - 1);
  const start = new Date(end);
  start.setUTCDate(start.getUTCDate() - 6);
  return { start: isoDay(start), end: isoDay(end) };
}
