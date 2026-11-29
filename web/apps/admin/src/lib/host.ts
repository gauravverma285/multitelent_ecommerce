/**
 * Host classification for the admin app. Mirrors the backend rule: the
 * console host is the platform; every other host is (potentially) a tenant.
 * The backend remains the authority - it rejects unknown tenant hosts.
 */
export type Surface = "console" | "tenant";

export function consoleHosts(): string[] {
  const raw = process.env.PLATFORM_CONSOLE_HOSTS ?? "console.localhost";
  return raw
    .split(",")
    .map((h) => h.trim().toLowerCase())
    .filter(Boolean);
}

export function normalizeHost(raw: string | null | undefined): string {
  return (raw ?? "").trim().toLowerCase().split(":")[0]!.replace(/\.$/, "");
}

export function surfaceForHost(raw: string | null | undefined, hosts = consoleHosts()): Surface {
  return hosts.includes(normalizeHost(raw)) ? "console" : "tenant";
}

/** Internal route-group prefixes that must never be requested directly. */
export const INTERNAL_PREFIXES = ["/console", "/tenant"] as const;

export function rewritePath(surface: Surface, pathname: string): string | null {
  if (INTERNAL_PREFIXES.some((p) => pathname === p || pathname.startsWith(`${p}/`))) {
    return null; // direct access to internal segments is not allowed
  }
  const rest = pathname === "/" ? "" : pathname;
  return `/${surface}${rest}`;
}
