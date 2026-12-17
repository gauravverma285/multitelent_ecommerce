import type * as adminApi from "@platform/api-client/admin";

export const EXPIRY_OPTIONS: { label: string; days: number | null }[] = [
  { label: "Never", days: null },
  { label: "30 days", days: 30 },
  { label: "90 days", days: 90 },
  { label: "1 year", days: 365 },
];

export function keyBadge(status: adminApi.ApiKeyStatusEnum): { label: string; tone: "success" | "warning" | "danger" } {
  if (status === "active") return { label: "Active", tone: "success" };
  if (status === "expired") return { label: "Expired", tone: "warning" };
  return { label: "Revoked", tone: "danger" };
}

/** "catalog:read, catalog:write" -> "Catalog (read, write)" grouped per area. */
export function scopeSummary(scopes: string[]): string {
  const areas = new Map<string, string[]>();
  for (const s of scopes) {
    const [area = s, level = ""] = s.split(":");
    areas.set(area, [...(areas.get(area) ?? []), level]);
  }
  return [...areas].map(([area, levels]) => `${area[0]!.toUpperCase()}${area.slice(1)} (${levels.join(", ")})`).join("; ");
}

export function apiBase(origin: string): { base: string; docs: string } {
  const o = origin.replace(/\/+$/, "");
  return { base: `${o}/api/public/v1`, docs: `${o}/api/public/docs` };
}
