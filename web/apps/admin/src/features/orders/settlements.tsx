"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, EmptyState, Field, Input, Table, TD, TH, THead } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { formatDateTime } from "@/lib/format";

import { defaultRange } from "./settlements-model";

const KEY = ["/api/v1/admin/payments/settlements"];
const money = (v: string | number) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(v));

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? `${f[0]}: ${f[1].join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

function Csv({ kind }: { kind: string }) {
  return (
    <a className="text-sm underline" href={`/api/v1/admin/payments/settlements/export?kind=${kind}`}>Download CSV</a>
  );
}

/** The Razorpay go-live checklist (Payments & shipping). */
export function GoLiveChecklist({ settings }: { settings: adminApi.PaymentSettings }) {
  const done = settings.checklist.filter((s) => s.done).length;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Razorpay go-live checklist</CardTitle>
        <CardDescription>
          {settings.key_mode === "live" ? "Live keys: real payments." : settings.key_mode === "test" ? "Test keys: no real money moves." : "No Razorpay keys yet."}
          {" "}{done} of {settings.checklist.length} done. Setup guide: docs/integrations/razorpay.md.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="grid gap-2 text-sm" aria-label="Go-live checklist">
          {settings.checklist.map((s) => (
            <li key={s.code} className="flex items-start gap-2">
              <Badge tone={s.done ? "success" : "neutral"}>{s.done ? "Done" : "To do"}</Badge>
              <span>
                {s.label}
                {s.detail ? <span className="block text-xs text-muted-foreground">{s.detail}</span> : null}
              </span>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-xs text-muted-foreground">
          {settings.last_webhook_at ? `Last webhook: ${settings.last_webhook_event} at ${formatDateTime(settings.last_webhook_at)}.` : "No webhook received yet."}
          {settings.live_payment_at ? ` First live payment: ${formatDateTime(settings.live_payment_at)}.` : ""}
        </p>
      </CardContent>
    </Card>
  );
}

export function SettlementsView({ canManage }: { canManage: boolean }) {
  const qc = useQueryClient();
  const report = useQuery({ queryKey: KEY, queryFn: async ({ signal }) => (await adminApi.paymentsSettlementsRetrieve({}, { signal })).data });
  const [range, setRange] = useState(() => defaultRange(new Date()));
  const [days, setDays] = useState<string | null>(null);
  const fetchNow = useMutation({
    mutationFn: async () => (await adminApi.paymentsSettlementsFetchCreate(range)).data,
    onSettled: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const saveDays = useMutation({
    mutationFn: async () => (await adminApi.paymentsSettlementsSettingsPartialUpdate({ unsettled_days: Number(days) })).data,
    onSuccess: () => { setDays(null); void qc.invalidateQueries({ queryKey: KEY }); },
  });
  const r = report.data;
  if (!r) return report.error ? <Alert variant="destructive">{errText(report.error)}</Alert> : null;
  return (
    <div className="grid gap-6">
      {canManage ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Fetch from Razorpay</CardTitle>
            <CardDescription>Settlements are fetched every morning for the last three days. Fetch a range (up to 31 days) here, for example after going live.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3">
            {fetchNow.error ? <Alert variant="destructive">{errText(fetchNow.error)}</Alert> : null}
            {fetchNow.data ? <Alert variant="success">Fetched {fetchNow.data.days} day{fetchNow.data.days === 1 ? "" : "s"}: {fetchNow.data.items} item{fetchNow.data.items === 1 ? "" : "s"}.</Alert> : null}
            <form className="flex flex-wrap items-end gap-3" aria-label="Fetch settlements" onSubmit={(e) => { e.preventDefault(); fetchNow.mutate(); }}>
              <Field label="From" htmlFor="st-start"><Input id="st-start" type="date" value={range.start} onChange={(e) => setRange((s) => ({ ...s, start: e.target.value }))} /></Field>
              <Field label="To" htmlFor="st-end"><Input id="st-end" type="date" value={range.end} onChange={(e) => setRange((s) => ({ ...s, end: e.target.value }))} /></Field>
              <Button type="submit" disabled={fetchNow.isPending}>{fetchNow.isPending ? "Fetching…" : "Fetch now"}</Button>
            </form>
            <p className="text-xs text-muted-foreground">
              {r.last_run_at ? `Last fetched ${formatDateTime(r.last_run_at)}.` : "Never fetched."}
              {r.last_error ? <span className="block text-red-700">Last fetch failed: {r.last_error}</span> : null}
            </p>
          </CardContent>
        </Card>
      ) : null}

      <section className="grid gap-2" aria-label="Settlements">
        <div className="flex items-center justify-between"><h2 className="text-lg font-semibold">Settlements</h2><Csv kind="settlements" /></div>
        {r.settlements.length ? (
          <Table aria-label="Settlements">
            <THead><tr><TH>Settled</TH><TH>UTR</TH><TH className="text-right">Gross</TH><TH className="text-right">Refunds</TH><TH className="text-right">Fees</TH><TH className="text-right">Tax</TH><TH className="text-right">Net</TH></tr></THead>
            <tbody>
              {r.settlements.map((s) => (
                <tr key={s.settlement_id}>
                  <TD className="text-xs">{s.settled_at ? formatDateTime(s.settled_at) : "—"}<span className="block text-muted-foreground">{s.settlement_id} · {s.items} items</span></TD>
                  <TD className="text-xs">{s.utr || "—"}</TD>
                  <TD className="text-right">{money(s.gross)}</TD><TD className="text-right">{money(s.refunds)}</TD>
                  <TD className="text-right">{money(s.fees)}</TD><TD className="text-right">{money(s.tax)}</TD>
                  <TD className="text-right font-medium">{money(s.net)}</TD>
                </tr>
              ))}
            </tbody>
          </Table>
        ) : <EmptyState>No settlements fetched yet.</EmptyState>}
      </section>

      <section className="grid gap-2" aria-label="Not settled yet">
        <div className="flex items-center justify-between"><h2 className="text-lg font-semibold">Paid but not settled after {r.unsettled_days} days</h2><Csv kind="unsettled" /></div>
        {canManage ? (
          <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); saveDays.mutate(); }}>
            <Field label="Late after (days)" htmlFor="st-days"><Input id="st-days" type="number" min={1} max={30} className="w-24" value={days ?? String(r.unsettled_days)} onChange={(e) => setDays(e.target.value)} /></Field>
            <Button type="submit" size="sm" variant="outline" disabled={days === null || saveDays.isPending}>Save</Button>
            {saveDays.error ? <span className="text-sm text-red-700">{errText(saveDays.error)}</span> : null}
          </form>
        ) : null}
        {r.unsettled.length ? (
          <Table aria-label="Not settled yet">
            <THead><tr><TH>Order</TH><TH>Razorpay payment</TH><TH>Paid</TH><TH className="text-right">Amount</TH></tr></THead>
            <tbody>
              {r.unsettled.map((u) => (
                <tr key={u.payment_id}><TD>{u.order_number}</TD><TD className="text-xs">{u.payment_id}</TD><TD className="text-xs">{u.paid_at ? formatDateTime(u.paid_at) : "—"} ({u.days} days)</TD><TD className="text-right">{money(u.amount)}</TD></tr>
              ))}
            </tbody>
          </Table>
        ) : <EmptyState>Every paid online payment older than {r.unsettled_days} days is settled.</EmptyState>}
      </section>

      <section className="grid gap-2" aria-label="Not matched">
        <div className="flex items-center justify-between"><h2 className="text-lg font-semibold">Settled but not matched to this store</h2><Csv kind="unmatched" /></div>
        <p className="text-xs text-muted-foreground">Payments or refunds in your Razorpay settlements with no order here: another website on the same Razorpay account, a payment link made in Razorpay, or something to look into.</p>
        {r.unmatched.length ? (
          <Table aria-label="Not matched">
            <THead><tr><TH>Razorpay id</TH><TH>Type</TH><TH>Settlement</TH><TH className="text-right">Amount</TH></tr></THead>
            <tbody>
              {r.unmatched.map((u) => (
                <tr key={u.entity_id}><TD className="text-xs">{u.entity_id}{u.order_id ? <span className="block text-muted-foreground">{u.order_id}</span> : null}</TD><TD>{u.type}</TD><TD className="text-xs">{u.settlement_id}{u.settled_at ? ` · ${formatDateTime(u.settled_at)}` : ""}</TD><TD className="text-right">{money(u.amount)}</TD></tr>
              ))}
            </tbody>
          </Table>
        ) : <EmptyState>Everything settled matches a payment or refund here.</EmptyState>}
      </section>

      <section className="grid gap-2" aria-label="Fees by month">
        <div className="flex items-center justify-between"><h2 className="text-lg font-semibold">Razorpay fees by month</h2><Csv kind="monthly_fees" /></div>
        {r.monthly_fees.length ? (
          <Table aria-label="Fees by month">
            <THead><tr><TH>Month</TH><TH className="text-right">Items</TH><TH className="text-right">Payments</TH><TH className="text-right">Fees</TH><TH className="text-right">Tax on fees</TH></tr></THead>
            <tbody>
              {r.monthly_fees.map((m) => (
                <tr key={m.month}><TD>{m.month}</TD><TD className="text-right">{m.items}</TD><TD className="text-right">{money(m.gross)}</TD><TD className="text-right">{money(m.fees)}</TD><TD className="text-right">{money(m.tax)}</TD></tr>
              ))}
            </tbody>
          </Table>
        ) : <EmptyState>No fees yet.</EmptyState>}
      </section>
    </div>
  );
}
