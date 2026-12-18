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
