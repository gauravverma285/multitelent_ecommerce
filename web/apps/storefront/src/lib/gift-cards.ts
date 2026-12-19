const ALPHABET = /^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{16}$/;

/** True when the text can be a gift card code (dashes, spaces and case do not matter). */
export function looksLikeCode(raw: string): boolean {
  return ALPHABET.test(raw.toUpperCase().replace(/[\s-]/g, ""));
}

/** A friendly message for a failed balance check. */
export function balanceErrorText(status: number, message: string): string {
  if (status === 429) return "Too many checks from this connection. Please try again in an hour.";
  if (status === 404) return message || "We couldn't find a gift card with that code.";
  return "Something went wrong. Please try again.";
}

type Shop = { preset_amounts: string[]; allow_custom: boolean; custom_min: string; custom_max: string };

/** The first problem with the purchase form, or null (the server checks again). */
export function purchaseProblem(f: { amount: string; name: string; email: string; sendOn: string }, s: Shop, today: string): string | null {
  const v = Number(f.amount);
  if (!f.amount || !Number.isFinite(v) || v <= 0) return "Choose an amount.";
  if (!s.preset_amounts.some((a) => Number(a) === v)) {
    if (!s.allow_custom) return "Choose one of the amounts shown.";
    if (v < Number(s.custom_min) || v > Number(s.custom_max)) return `Choose an amount from ₹${Number(s.custom_min).toLocaleString("en-IN")} to ₹${Number(s.custom_max).toLocaleString("en-IN")}.`;
  }
  if (!f.name.trim()) return "Who is it for?";
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(f.email.trim())) return "Enter the recipient's email address.";
  if (f.sendOn && f.sendOn < today) return "The send date has passed.";
  return null;
}
