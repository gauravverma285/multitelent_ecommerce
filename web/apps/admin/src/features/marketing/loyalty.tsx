"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, FormField, Input, PageHeader, Table, TD, TH, THead } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import { adjustProblem, changed, explain, type LoyaltyForm, toForm } from "./loyalty-model";
import { MarketingNav } from "./marketing-screens";

const can = (perms: readonly string[], p: string) => perms.includes(p);
const SETTINGS_KEY = ["/api/v1/admin/loyalty/settings"];

function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

const LABELS: Record<keyof LoyaltyForm, { label: string; hint: string }> = {
  points_per_100: { label: "Points per ₹100", hint: "Earned on what the customer paid for items (after coupons), not shipping. Decimals allowed." },
  first_order_bonus: { label: "First order bonus", hint: "Extra points on a customer's first delivered order. 0 for none." },
  signup_bonus: { label: "Sign-up bonus", hint: "Points when a new customer verifies their email. 0 for none." },
  point_value: { label: "Value of 1 point (₹)", hint: "What a point is worth when it is spent." },
  min_redeem_points: { label: "Minimum points to spend", hint: "Customers can use points at checkout once they have this many." },
  max_redeem_percent: { label: "Most of an order points may pay (%)", hint: "Of the items after coupons. At least ₹1 is always left to pay." },
  expiry_months: { label: "Points expire after (months)", hint: "0 = never. Customers are emailed 14 days before." },
};

export function LoyaltyScreen() {
  const { me } = useSession();
  const on = me.modules.includes("loyalty");
  return (
    <div className="grid gap-6">
      <MarketingNav />
      <PageHeader
        title="Loyalty points"
        description="Customers earn points on delivered orders. Points stay pending until the return window has passed, so a returned order earns nothing."
      />
      {!on ? (
        <Alert>Loyalty points are off for this store. Turn on the Loyalty points module in Settings → Modules.</Alert>
      ) : (
        <>
          {can(me.permissions, "loyalty.settings.manage_settings") ? <SettingsCard /> : null}
          {can(me.permissions, "loyalty.points.view") ? <Customers canEdit={can(me.permissions, "loyalty.points.edit")} /> : null}
        </>
      )}
    </div>
  );
}

function SettingsCard() {
  const qc = useQueryClient();
  const s = useQuery({ queryKey: SETTINGS_KEY, queryFn: async ({ signal }) => (await adminApi.loyaltySettingsRetrieve({ signal })).data });
  if (!s.data) return null;
  return <SettingsForm initial={toForm(s.data)} onSaved={(d) => qc.setQueryData(SETTINGS_KEY, d)} />;
}

function SettingsForm({ initial, onSaved }: { initial: LoyaltyForm; onSaved: (d: adminApi.LoyaltySettings) => void }) {
  const [form, setForm] = useState<LoyaltyForm>(initial);
  const [base, setBase] = useState<LoyaltyForm>(initial);
  const [saved, setSaved] = useState(false);
  const save = useMutation({
    mutationFn: async () => (await adminApi.loyaltySettingsPartialUpdate(changed(base, form) as adminApi.PatchedLoyaltySettingsWriteRequest)).data,
    onSuccess: (d) => { onSaved(d); const next = toForm(d); setBase(next); setForm(next); setSaved(true); },
    onMutate: () => setSaved(false),
  });
  const errs = fieldErrors(save.error);
  const dirty = Object.keys(changed(base, form)).length > 0;
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Rules</CardTitle></CardHeader>
      <CardContent>
        <form aria-label="Loyalty rules" className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          <p className="text-sm text-muted-foreground" aria-live="polite">{explain(form)}</p>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {(Object.keys(LABELS) as (keyof LoyaltyForm)[]).map((k) => (
              <FormField key={k} label={LABELS[k].label} hint={LABELS[k].hint} name={k} inputMode="decimal"
                value={form[k]} error={errs[k]} onChange={(e) => { setForm({ ...form, [k]: e.target.value }); setSaved(false); }} />
            ))}
          </div>
          {save.error && !Object.keys(errs).length ? <Alert variant="destructive">{(save.error as Error).message}</Alert> : null}
          {saved ? <Alert variant="success">Loyalty rules saved.</Alert> : null}
          <div><Button type="submit" disabled={!dirty || save.isPending}>{save.isPending ? "Saving…" : "Save rules"}</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}

function Customers({ canEdit }: { canEdit: boolean }) {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const accounts = useQuery({
    queryKey: ["/api/v1/admin/loyalty/accounts"],
    queryFn: async ({ signal }) => (await adminApi.loyaltyAccountsRetrieve(undefined, { signal })).data,
  });
  const found = useQuery({
    queryKey: ["/api/v1/admin/loyalty/customer-search", term],
    queryFn: async ({ signal }) => (await adminApi.loyaltyCustomerSearchList({ q: term }, { signal })).data,
    enabled: term.length >= 2,
  });
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_1.2fr]">
      <Card>
        <CardHeader><CardTitle className="text-base">Customers</CardTitle></CardHeader>
        <CardContent className="grid gap-3">
          {accounts.data ? (
            <p className="text-sm text-muted-foreground">
              {accounts.data.total_balance.toLocaleString("en-IN")} points to spend · {accounts.data.total_pending.toLocaleString("en-IN")} pending
            </p>
          ) : null}
          <form className="flex gap-2" role="search" onSubmit={(e) => { e.preventDefault(); setTerm(q.trim()); }}>
            <Input aria-label="Find a customer" placeholder="Email, name or phone" value={q} onChange={(e) => setQ(e.target.value)} />
            <Button type="submit" variant="outline">Find</Button>
          </form>
          {term.length >= 2 && found.data ? (
            found.data.length ? (
              <ul className="grid gap-1" aria-label="Search results">
                {found.data.map((c) => (
                  <li key={c.customer_id}>
                    <button type="button" className="w-full rounded px-2 py-1 text-left text-sm hover:bg-muted" onClick={() => setSelected(c.customer_id)}>
                      {c.name || c.email} <span className="text-xs text-muted-foreground">{c.email}</span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-muted-foreground">No customer matches “{term}”.</p>
          ) : null}
          {accounts.data?.results.length ? (
            <Table>
              <THead><tr><TH>Customer</TH><TH className="text-right">Points</TH><TH className="text-right">Pending</TH></tr></THead>
              <tbody>
                {accounts.data.results.map((a) => (
                  <tr key={a.customer_id} className={a.customer_id === selected ? "bg-muted" : undefined}>
                    <TD><button type="button" className="text-left hover:underline" onClick={() => setSelected(a.customer_id)}>{a.name || a.email}</button>{a.name ? <span className="block text-xs text-muted-foreground">{a.email}</span> : null}</TD>
                    <TD className="text-right tabular-nums">{(a.balance ?? 0).toLocaleString("en-IN")}</TD>
                    <TD className="text-right tabular-nums">{(a.pending ?? 0).toLocaleString("en-IN")}</TD>
                  </tr>
                ))}
              </tbody>
            </Table>
          ) : accounts.data ? <EmptyState>No points yet. Customers appear here once they earn points.</EmptyState> : null}
        </CardContent>
      </Card>
      {selected ? <CustomerPoints key={selected} id={selected} canEdit={canEdit} /> : (
        <Card><CardContent className="pt-6 text-sm text-muted-foreground">Choose a customer to see their points and history.</CardContent></Card>
      )}
    </div>
  );
}

const KIND_TONE: Record<string, "neutral" | "success" | "warning" | "danger" | "info"> = {
  earn: "success", bonus: "success", restore: "info", adjust: "neutral", redeem: "warning", expire: "neutral", reverse: "danger",
};

function CustomerPoints({ id, canEdit }: { id: string; canEdit: boolean }) {
  const qc = useQueryClient();
  const key = ["/api/v1/admin/loyalty/customers", id];
  const c = useQuery({ queryKey: key, queryFn: async ({ signal }) => (await adminApi.loyaltyCustomersRetrieve(id, { signal })).data });
  const [points, setPoints] = useState("");
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const adjust = useMutation({
    mutationFn: async () => (await adminApi.loyaltyCustomersAdjustCreate(id, { points: Number(points), note: note.trim() })).data,
    onSuccess: (d) => {
      qc.setQueryData(key, d);
      void qc.invalidateQueries({ queryKey: ["/api/v1/admin/loyalty/accounts"] });
      setDone(`${Number(points) > 0 ? "Added" : "Removed"} ${Math.abs(Number(points))} points.`);
      setPoints(""); setNote("");
    },
  });
  if (!c.data) return <Card><CardContent className="pt-6 text-sm text-muted-foreground">Loading…</CardContent></Card>;
  const d = c.data;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{d.name || d.email}</CardTitle>
        <p className="text-sm text-muted-foreground">{d.email}</p>
      </CardHeader>
      <CardContent className="grid gap-4">
        <dl className="grid grid-cols-3 gap-2 text-sm" aria-label="Points summary">
          <div><dt className="text-muted-foreground">Points</dt><dd className="text-lg font-semibold tabular-nums">{d.summary.balance.toLocaleString("en-IN")}</dd></div>
          <div><dt className="text-muted-foreground">Pending</dt><dd className="text-lg font-semibold tabular-nums">{d.summary.pending.toLocaleString("en-IN")}</dd></div>
          <div><dt className="text-muted-foreground">Worth</dt><dd className="text-lg font-semibold tabular-nums">₹{Number(d.summary.value).toLocaleString("en-IN", { minimumFractionDigits: 2 })}</dd></div>
        </dl>
        {d.summary.next_expiry_at ? (
          <p className="text-sm text-muted-foreground">{d.summary.next_expiry_points} points expire on {formatDateTime(d.summary.next_expiry_at)}.</p>
        ) : null}
        {canEdit ? (
          <form aria-label="Adjust points" className="grid gap-2 rounded-md border p-3" onSubmit={(e) => {
            e.preventDefault(); setDone(null);
            const p = adjustProblem(points, note, d.summary.balance);
            setProblem(p);
            if (!p) adjust.mutate();
          }}>
            <div className="grid gap-2 sm:grid-cols-[8rem_1fr]">
              <FormField label="Points" name="points" inputMode="numeric" placeholder="e.g. 50 or -20" value={points} onChange={(e) => setPoints(e.target.value)} />
              <FormField label="Reason (shown to the customer)" name="note" maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />
            </div>
            {problem ? <Alert variant="destructive">{problem}</Alert> : null}
            {adjust.error ? <Alert variant="destructive">{(adjust.error as Error).message}</Alert> : null}
            {done ? <Alert variant="success">{done}</Alert> : null}
            <div><Button type="submit" variant="outline" disabled={adjust.isPending}>Adjust points</Button></div>
          </form>
        ) : null}
        {d.entries.length ? (
          <Table aria-label="Points history">
            <THead><tr><TH>When</TH><TH>What</TH><TH className="text-right">Points</TH></tr></THead>
            <tbody>
              {d.entries.map((e) => (
                <tr key={e.id}>
                  <TD className="whitespace-nowrap text-xs">{formatDateTime(e.created_at)}</TD>
                  <TD>
                    <Badge tone={KIND_TONE[e.kind] ?? "neutral"}>{e.kind_label}</Badge>{" "}
                    {e.status !== "posted" ? <Badge tone={e.status === "pending" ? "info" : "neutral"}>{e.status_label}</Badge> : null}
                    <span className="block text-xs text-muted-foreground">
                      {e.note}{e.status === "pending" && e.available_at ? ` · available ${formatDateTime(e.available_at)}` : ""}
                    </span>
                  </TD>
                  <TD className={`text-right tabular-nums ${e.status === "cancelled" ? "line-through text-muted-foreground" : ""}`}>{e.points > 0 ? `+${e.points}` : e.points}</TD>
                </tr>
              ))}
            </tbody>
          </Table>
        ) : <p className="text-sm text-muted-foreground">No points history yet.</p>}
      </CardContent>
    </Card>
  );
}
