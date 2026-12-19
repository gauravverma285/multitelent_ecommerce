/** Referral helpers (unit tested). The server checks every code; these only tidy input. */

export const REF_COOKIE = "ref";
export const REF_COOKIE_DAYS = 30;
const ALPHABET = /^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{8}$/;

/** "abcd-efgh" -> "ABCDEFGH"; anything that is not a possible code -> "". */
export function normalizeCode(raw: string | null | undefined): string {
  const code = (raw ?? "").toUpperCase().replace(/[\s-]/g, "");
  return ALPHABET.test(code) ? code : "";
}

/** The `ref` cookie's code, from `document.cookie`. */
export function codeFromCookie(cookie: string): string {
  for (const part of cookie.split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === REF_COOKIE) return normalizeCode(decodeURIComponent(v.join("=")));
  }
  return "";
}

/** The Set-Cookie value for the /r/<code> link (30 days, sent only to this store). */
export function refCookie(code: string, secure: boolean): string {
  const maxAge = REF_COOKIE_DAYS * 24 * 60 * 60;
  return `${REF_COOKIE}=${code}; Path=/; Max-Age=${maxAge}; SameSite=Lax${secure ? "; Secure" : ""}`;
}

/** Share text and links for the account page. */
export function shareLinks(link: string, store: string, offer: string) {
  const text = offer
    ? `Join me at ${store}: you get ${offer}. ${link}`
    : `Join me at ${store}: ${link}`;
  return {
    text,
    whatsapp: `https://wa.me/?text=${encodeURIComponent(text)}`,
    email: `mailto:?subject=${encodeURIComponent(`An invitation to ${store}`)}&body=${encodeURIComponent(text)}`,
  };
}
