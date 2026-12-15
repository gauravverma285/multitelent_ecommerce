/**
 * A same-site path to go to after sign-in (`?next=`), or `fallback`.
 *
 * Only plain paths are accepted. `//evil.example` and `/\evil.example` are refused: browsers read
 * both as another host (a backslash counts as a slash in URLs), which would turn the sign-in page
 * into an open redirect. Control characters are refused too, since browsers strip them.
 */
export function safeLocalPath(raw: string | null | undefined, fallback: string): string {
  if (!raw || raw.length > 2000 || !raw.startsWith("/")) return fallback;
  // eslint-disable-next-line no-control-regex
  if (/[\\\u0000-\u001f\u007f]/.test(raw)) return fallback;
  if (raw.startsWith("//")) return fallback;
  return raw;
}
