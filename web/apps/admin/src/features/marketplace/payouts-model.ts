import type * as adminApi from "@platform/api-client/admin";

export type Tone = "neutral" | "success" | "warning" | "danger" | "info";

export const PAYOUT_STATUS: Record<string, { label: string; tone: Tone }> = {
  proposed: { label: "Proposed", tone: "info" },
  approved: { label: "Approved", tone: "warning" },
  processing: { label: "Processing", tone: "warning" },
  processed: { label: "Paid", tone: "success" },
  reversed: { label: "Reversed", tone: "danger" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export type PayoutAction = "cancel" | "retry" | "refresh";

/** What staff can do with a payout right now. An approved payout that was already sent once
 * cannot be cancelled (RazorpayX may have it): Retry sends the same request again safely. */
export function payoutActions(p: Pick<adminApi.Payout, "method" | "status" | "attempts" | "provider_payout_id">): PayoutAction[] {
  if (p.method !== "razorpayx") return [];
  if (p.status === "proposed") return ["cancel"];
  if (p.status === "approved") return (p.attempts ?? 0) > 0 && !p.provider_payout_id ? ["retry"] : (p.attempts ?? 0) > 0 ? [] : ["cancel"];
  if (p.status === "processing" && p.provider_payout_id) return ["refresh"];
  return [];
}

/** Proposed payouts on this page that can be approved together. */
export function approvable(rows: readonly Pick<adminApi.Payout, "id" | "status">[]): string[] {
  return rows.filter((p) => p.status === "proposed").map((p) => p.id);
}

/** Keep only selected ids that are still approvable (after a refetch). */
export function keepSelected(selected: readonly string[], rows: readonly Pick<adminApi.Payout, "id" | "status">[]): string[] {
  const open = new Set(approvable(rows));
  return selected.filter((id) => open.has(id));
}

export function total(rows: readonly Pick<adminApi.Payout, "id" | "amount">[], ids: readonly string[]): number {
  const set = new Set(ids);
  return rows.filter((p) => set.has(p.id)).reduce((s, p) => s + Number(p.amount), 0);
}
