"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, EmptyState, Field, Input, Select, Table, TD, TH, THead } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { formatDateTime } from "@/lib/format";

import { PAYOUT_STATUS, approvable, keepSelected, payoutActions, total } from "./payouts-model";

const M = "/api/v1/admin/marketplace";
const SETTINGS = [M, "payout-settings"];
const money = (v: string | number) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(v));

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? `${f[0]}: ${f[1].join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

export function usePayoutSettings(enabled: boolean) {
  return useQuery({ queryKey: SETTINGS, enabled, queryFn: async ({ signal }) => (await adminApi.marketplacePayoutSettingsRetrieve({ signal })).data });
}

/** The RazorpayX account to pay from, the smallest balance worth paying and the bank mode. */
export function PayoutSettingsCard({ settings }: { settings: adminApi.PayoutSettings }) {
  const qc = useQueryClient();
  const [account, setAccount] = useState(settings.account ?? "");
  const [minimum, setMinimum] = useState(settings.minimum);
  const [mode, setMode] = useState(settings.mode);
  const [saved, setSaved] = useState(false);
  const save = useMutation({
    mutationFn: async () => (await adminApi.marketplacePayoutSettingsPartialUpdate({ account: account || null, minimum, mode })).data,
    onSuccess: (d) => { setSaved(true); qc.setQueryData(SETTINGS, d); },
  });
  const changed = () => setSaved(false);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Automatic payouts (RazorpayX)</CardTitle>
        <CardDescription>Propose payouts from sellers&apos; available balances, approve them, and RazorpayX pays each seller&apos;s bank account or UPI id.</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="grid gap-4" aria-label="Payout settings" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          {save.error ? <Alert variant="destructive">{errText(save.error)}</Alert> : null}
          {saved && !save.error ? <Alert variant="success">Payout settings saved.</Alert> : null}
          {settings.account && !settings.account_ready ? <Alert>The chosen RazorpayX account is not enabled (or needs attention). Test and enable it in Integrations.</Alert> : null}
          <div className="grid gap-4 md:grid-cols-3">
            <Field label="Pay from" htmlFor="po-account" hint={settings.accounts.length ? undefined : "Connect RazorpayX Payouts in Settings → Integrations first."}>
              <select id="po-account" className="h-10 rounded-md border border-input bg-background px-3 text-sm" value={account} onChange={(e) => { changed(); setAccount(e.target.value); }}>
                <option value="">None (manual payouts only)</option>
                {settings.accounts.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
              </select>
            </Field>
            <Field label="Minimum payout (₹)" htmlFor="po-minimum" hint="Smaller balances wait for the next round.">
              <Input id="po-minimum" inputMode="decimal" value={minimum} onChange={(e) => { changed(); setMinimum(e.target.value); }} />
            </Field>
            <Field label="Bank transfer mode" htmlFor="po-mode" hint="Payouts to a UPI id always use UPI.">
              <Select id="po-mode" value={mode} onChange={(e) => { changed(); setMode(e.target.value); }}>
                {settings.mode_choices.map((m) => <option key={m} value={m}>{m}</option>)}
              </Select>
            </Field>
          </div>
          <p className="text-xs text-muted-foreground">
            RazorpayX webhook URL: <code>https://&lt;your store domain&gt;{settings.webhook_path}</code>. Use the webhook secret saved with the account in <Link className="underline" href="/settings/integrations">Integrations</Link>.
          </p>
          <div><Button type="submit" disabled={save.isPending}>Save payout settings</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}

/** Payouts list with proposing, bulk approval and per-payout actions. */
export function PayoutsList({ canPropose, canApprove, ready }: { canPropose: boolean; canApprove: boolean; ready: boolean }) {
  const qc = useQueryClient();
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const list = useQuery({
    queryKey: [M, "payouts", page, status],
    queryFn: async ({ signal }) => (await adminApi.marketplacePayoutsList({ page, ...(status ? { status: status as adminApi.MarketplacePayoutsListStatus } : {}) }, { signal })).data,
    placeholderData: (p) => p,
  });
  const rows = list.data?.results ?? [];
  const chosen = keepSelected(selected, rows);
  const refresh = () => { setSelected([]); void qc.invalidateQueries({ queryKey: [M] }); };
  const propose = useMutation({
    mutationFn: async () => (await adminApi.marketplacePayoutsProposeCreate()).data,
    onSuccess: (d) => { setNotice(d.length ? `${d.length} payout${d.length === 1 ? "" : "s"} proposed (${money(total(d, d.map((p) => p.id)))}). Review and approve them below.` : "No seller has an available balance above the minimum (or they already have a payout in progress)."); refresh(); },
  });
  const approve = useMutation({
    mutationFn: async (ids: string[]) => (await adminApi.marketplacePayoutsApproveCreate({ ids })).data,
    onSuccess: (d) => { setNotice(`${d.length} payout${d.length === 1 ? "" : "s"} approved and sent to RazorpayX.`); refresh(); },
  });
  const act = useMutation({
    mutationFn: async ({ id, action }: { id: string; action: "cancel" | "retry" | "refresh" }) => {
      if (action === "cancel") return (await adminApi.marketplacePayoutsCancelCreate(id)).data;
      if (action === "retry") return (await adminApi.marketplacePayoutsRetryCreate(id)).data;
      return (await adminApi.marketplacePayoutsRefreshCreate(id)).data;
    },
    onSuccess: (p) => { setNotice(`Payout to ${p.seller_name}: ${PAYOUT_STATUS[p.status ?? ""]?.label ?? p.status}.`); refresh(); },
  });
  const error = propose.error ?? approve.error ?? act.error;
  const open = approvable(rows);
  return (
    <div className="grid gap-3">
      {error ? <Alert variant="destructive">{errText(error)}</Alert> : null}
      {notice && !error ? <Alert variant="success">{notice}</Alert> : null}
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Status" htmlFor="po-status">
          <Select id="po-status" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
            <option value="">All</option>
            {Object.entries(PAYOUT_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </Select>
        </Field>
        {canPropose && ready ? <Button variant="outline" disabled={propose.isPending} onClick={() => { setNotice(null); propose.mutate(); }}>Propose payouts</Button> : null}
        {canApprove && chosen.length ? (
          <Button disabled={approve.isPending} onClick={() => { setNotice(null); approve.mutate(chosen); }}>
            Approve {chosen.length} ({money(total(rows, chosen))})
          </Button>
        ) : null}
      </div>
      {rows.length ? (
        <Table aria-label="Payouts">
          <THead>
            <tr>
              {canApprove && open.length ? (
                <TH><input type="checkbox" aria-label="Select all proposed payouts" checked={chosen.length === open.length} onChange={(e) => setSelected(e.target.checked ? open : [])} /></TH>
              ) : null}
              <TH>Date</TH><TH>Seller</TH><TH>Pays to</TH><TH>Status</TH><TH>Reference</TH><TH className="text-right">Amount</TH><TH />
            </tr>
          </THead>
          <tbody>
            {rows.map((p) => {
              const st = PAYOUT_STATUS[p.status ?? ""] ?? { label: p.status ?? "", tone: "neutral" as const };
              return (
                <tr key={p.id} className="align-top">
                  {canApprove && open.length ? (
                    <TD>{p.status === "proposed" ? <input type="checkbox" aria-label={`Select payout to ${p.seller_name}`} checked={chosen.includes(p.id)} onChange={(e) => setSelected((s) => (e.target.checked ? [...s, p.id] : s.filter((x) => x !== p.id)))} /> : null}</TD>
                  ) : null}
                  <TD className="text-xs">{formatDateTime(p.created_at)}</TD>
                  <TD>{p.seller_name}</TD>
                  <TD className="text-xs">
                    {p.method === "razorpayx" ? <>{p.destination}{p.mode ? ` · ${p.mode}` : ""}</> : "Recorded by hand"}
                    {p.details_changed ? <span className="block font-medium text-amber-700">Seller changed payout details after this was proposed</span> : null}
                  </TD>
                  <TD><Badge tone={st.tone}>{st.label}</Badge></TD>
                  <TD className="text-xs">
                    {p.reference || "—"}
                    {p.note ? <span className="block text-muted-foreground">{p.note}</span> : null}
                    {p.failure_reason ? <span className="block text-red-700">{p.failure_reason}</span> : null}
                  </TD>
                  <TD className="text-right">{money(p.amount)}</TD>
                  <TD>
                    <div className="flex gap-1">
                      {payoutActions(p).filter((a) => a === "refresh" || canApprove).map((a) => (
                        <Button key={a} size="sm" variant="ghost" disabled={act.isPending} onClick={() => { setNotice(null); act.mutate({ id: p.id, action: a }); }}>
                          {a === "cancel" ? "Cancel" : a === "retry" ? "Retry" : "Check status"}
                        </Button>
                      ))}
                    </div>
                  </TD>
                </tr>
              );
            })}
          </tbody>
        </Table>
      ) : list.data ? <EmptyState>{status ? "No payouts with this status." : "No payouts yet."}</EmptyState> : null}
      {(list.data?.count ?? 0) > rows.length || page > 1 ? (
        <div className="flex items-center gap-2 text-sm">
          <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <span>Page {page}</span>
          <Button size="sm" variant="outline" disabled={!list.data?.next} onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      ) : null}
    </div>
  );
}
