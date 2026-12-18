"use client";

import * as storeApi from "@platform/api-client/store";
import { Card, CardContent, CardHeader, CardTitle } from "@platform/ui";
import { useQuery } from "@tanstack/react-query";

import { useCustomer } from "@/features/auth/hooks";
import { earnText, pointsFor } from "@/lib/loyalty";

/** The store's points programme and, when signed in, the customer's points. */
export function useLoyalty() {
  const { customer } = useCustomer();
  return useQuery({
    queryKey: ["/api/v1/store/loyalty", customer?.id ?? "guest"],
    queryFn: async ({ signal }) => (await storeApi.loyaltyRetrieve({ signal })).data,
    staleTime: 60_000,
  });
}

/** "Earn N points" under a price, when the store runs loyalty points. */
export function EarnPoints({ amount }: { amount: string | number | null | undefined }) {
  const loyalty = useLoyalty();
  const program = loyalty.data?.enabled ? loyalty.data.program : null;
  const text = program && amount !== null && amount !== undefined ? earnText(pointsFor(amount, program.points_per_100)) : null;
  if (!text) return null;
  return <p className="text-sm text-muted-foreground" data-testid="earn-points">{text} once delivered</p>;
}

const dateFmt = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric" });
const fmt = (iso: string) => dateFmt.format(new Date(iso));

/** Account page: balance, pending points, next expiry and recent history. */
export function PointsCard() {
  const loyalty = useLoyalty();
  const d = loyalty.data;
  if (!d?.enabled || !d.account || !d.program) return null;
  const a = d.account;
  return (
    <Card>
      <CardHeader><CardTitle>Your points</CardTitle></CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3" aria-label="Points">
          <div><dt className="text-muted-foreground">To spend</dt><dd className="text-xl font-semibold" data-testid="points-balance">{a.balance.toLocaleString("en-IN")}</dd></div>
          <div><dt className="text-muted-foreground">Worth</dt><dd className="text-xl font-semibold">₹{Number(a.value).toLocaleString("en-IN", { minimumFractionDigits: 2 })}</dd></div>
          <div><dt className="text-muted-foreground">Pending</dt><dd className="text-xl font-semibold" data-testid="points-pending">{a.pending.toLocaleString("en-IN")}</dd></div>
        </dl>
        {a.pending ? <p className="text-muted-foreground">Pending points become yours once the return period for the order has passed.</p> : null}
        {a.next_expiry_at && a.next_expiry_points ? (
          <p>{a.next_expiry_points.toLocaleString("en-IN")} points expire on {fmt(a.next_expiry_at)}.</p>
        ) : null}
        {d.entries.length ? (
          <ul className="grid gap-1" aria-label="Points history">
            {d.entries.slice(0, 10).map((e) => (
              <li key={e.id} className="flex justify-between gap-4 border-t border-border pt-1">
                <span>
                  {e.note || e.kind_label}
                  <span className="block text-xs text-muted-foreground">
                    {fmt(e.created_at)}{e.status === "pending" ? " · pending" : e.status === "cancelled" ? " · cancelled" : ""}
                  </span>
                </span>
                <span className={`tabular-nums ${e.status === "cancelled" ? "line-through text-muted-foreground" : ""}`}>{e.points > 0 ? `+${e.points}` : e.points}</span>
              </li>
            ))}
          </ul>
        ) : <p className="text-muted-foreground">Earn {d.program.points_per_100.replace(/\.00$/, "")} points for every ₹100 you spend.</p>}
      </CardContent>
    </Card>
  );
}
