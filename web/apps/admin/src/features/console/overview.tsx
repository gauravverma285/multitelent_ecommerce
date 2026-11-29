"use client";

import { useAnalyticsOverviewRetrieve } from "@platform/api-client/platform";
import { Alert, Card, CardContent, CardHeader, CardTitle, PageHeader } from "@platform/ui";

import { formatMoney } from "@/lib/format";

function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <p className="text-sm text-muted-foreground">{label}</p>
        <CardTitle className="text-3xl">{value}</CardTitle>
      </CardHeader>
    </Card>
  );
}

function Breakdown({ title, rows }: { title: string; rows: { key: string; count: number }[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{title}</CardTitle>
      </CardHeader>
      <CardContent>
        {rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">No data yet.</p>
        ) : (
          <ul className="grid gap-2 text-sm">
            {rows.map((r) => (
              <li key={r.key} className="flex justify-between">
                <span className="capitalize">{r.key.replace(/_/g, " ")}</span>
                <span className="font-medium tabular-nums">{r.count}</span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

export function ConsoleOverview() {
  const q = useAnalyticsOverviewRetrieve();
  if (q.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (q.isError) return <Alert variant="destructive">{q.error.message}</Alert>;
  const d = q.data.data;
  const newTenants = d.tenants_created_last_30_days.reduce((sum, p) => sum + p.count, 0);
  const mrr = Object.entries(d.monthly_recurring_revenue_minor);
  return (
    <div>
      <PageHeader title="Platform overview" description="Live figures across every store." />
      <div className="grid gap-4 md:grid-cols-4">
        <Stat label="Stores" value={d.tenants_total} />
        <Stat label="New stores (30 days)" value={newTenants} />
        <Stat
          label="Monthly recurring revenue"
          value={mrr.length ? mrr.map(([cur, v]) => formatMoney(v, cur)).join(" + ") : "—"}
        />
        <Stat label="Open support tickets" value={d.open_support_tickets} />
      </div>
      <div className="mt-4 grid gap-4 md:grid-cols-3">
        <Breakdown title="Stores by status" rows={d.tenants_by_status} />
        <Breakdown title="Subscriptions by plan" rows={d.subscriptions_by_plan} />
        <Breakdown title="Users by type" rows={d.users_by_type} />
      </div>
    </div>
  );
}
