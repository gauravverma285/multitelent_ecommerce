"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

export const money = (v: string | number | null | undefined) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(v ?? 0));
const SHIFT_KEY = "pos.shift";
const CTX = ["/api/v1/admin/pos/context"];
const can = (perms: readonly string[], p: string) => perms.includes(p);

export function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? `${f[0]}: ${f[1].join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

export const usePosContext = () =>
  useQuery({ queryKey: CTX, queryFn: async ({ signal }) => (await adminApi.posContextRetrieve({ signal })).data, retry: false });

/** The open shift this browser rings sales up on, for the chosen shop. */
export function useCurrentShift(ctx: adminApi.PosContext | undefined, location: string) {
  const [picked, setPicked] = useState<string>(() => (typeof window !== "undefined" ? window.localStorage.getItem(SHIFT_KEY) ?? "" : ""));
  const here = (ctx?.open_shifts ?? []).filter((s) => !location || s.location === location);
  const current = here.find((s) => s.id === picked) ?? (here.length === 1 ? here[0] : undefined);
  const choose = (id: string) => { setPicked(id); window.localStorage.setItem(SHIFT_KEY, id); };
  return { current, here, choose };
}

/** Shift status above the till: open a shift, switch register, links to the report and refunds. */
export function ShiftBar({ ctx, location, shift }: { ctx: adminApi.PosContext; location: string; shift: ReturnType<typeof useCurrentShift> }) {
  const { me } = useSession();
  const qc = useQueryClient();
  const [register, setRegister] = useState("Till 1");
  const [opening, setOpening] = useState("");
  const open = useMutation({
    mutationFn: async () => (await adminApi.posShiftsCreate({ location, register, opening_float: opening || "0" })).data,
    onSuccess: (s) => { shift.choose(s.id); void qc.invalidateQueries({ queryKey: CTX }); },
  });
  const { current } = shift;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-md border border-border p-3 text-sm" role="region" aria-label="Shift">
      {current ? (
        <>
          <span><strong>{current.register}</strong> · shift {current.number} · opened {formatDateTime(current.opened_at)}</span>
          {shift.here.length > 1 ? (
            <Select aria-label="Register" className="w-40" value={current.id} onChange={(e) => shift.choose(e.target.value)}>
              {shift.here.map((s) => <option key={s.id} value={s.id}>{s.register}</option>)}
            </Select>
          ) : null}
          <Link className="underline" href={`/pos/shifts/${current.id}`}>Shift report, cash in/out, close</Link>
        </>
      ) : can(me.permissions, "pos.shift.create") ? (
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); open.mutate(); }}>
          <span className="self-center">{ctx.require_shift ? "Open a shift to start selling." : "No shift open (optional)."}</span>
          <Input aria-label="Register name" className="w-32" value={register} onChange={(e) => setRegister(e.target.value)} />
          <Input aria-label="Starting float" className="w-32" inputMode="decimal" placeholder="Float, e.g. 2000" value={opening} onChange={(e) => setOpening(e.target.value)} />
          <Button type="submit" size="sm" disabled={open.isPending || !location}>Open shift</Button>
          {open.error ? <span role="alert" className="text-red-700">{errText(open.error)}</span> : null}
        </form>
      ) : (
        <span>{ctx.require_shift ? "Ask a manager to open a shift on this till." : "No shift open."}</span>
      )}
      {can(me.permissions, "pos.refund.create") ? <Link className="ml-auto underline" href="/pos/refund">Refund a sale</Link> : null}
      {can(me.permissions, "pos.sale.view") ? <Link className="underline" href="/pos/shifts">Shifts</Link> : null}
    </div>
  );
}

export function ShiftsScreen() {
  const { me } = useSession();
  const shifts = useQuery({ queryKey: ["/api/v1/admin/pos/shifts"], queryFn: async ({ signal }) => (await adminApi.posShiftsList({}, { signal })).data, retry: false });
  const manage = can(me.permissions, "pos.settings.manage_settings");
  const settings = useQuery({ queryKey: ["/api/v1/admin/pos/settings"], enabled: manage, queryFn: async ({ signal }) => (await adminApi.posSettingsRetrieve({ signal })).data });
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: async (require_shift: boolean) => (await adminApi.posSettingsPartialUpdate({ require_shift })).data,
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["/api/v1/admin/pos/settings"] }); void qc.invalidateQueries({ queryKey: CTX }); },
  });
  if (shifts.isError) return <Alert>{errText(shifts.error)}</Alert>;
  return (
    <div className="grid gap-6">
      <Link href="/pos" className="text-sm text-muted-foreground underline">← Point of sale</Link>
      <PageHeader title="Till shifts" description="Each register opens a shift with a float and closes it with a cash count." />
      {manage && settings.data ? (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={settings.data.require_shift} disabled={save.isPending} onChange={(e) => save.mutate(e.target.checked)} />
          Require an open shift to sell
        </label>
      ) : null}
      {shifts.data && !shifts.data.length ? <EmptyState>No shifts yet.</EmptyState> : null}
      {shifts.data?.length ? (
        <Table aria-label="Shifts">
          <THead><tr><TH>Shift</TH><TH>Till</TH><TH>Opened</TH><TH>Status</TH><TH className="text-right">Expected</TH><TH className="text-right">Counted</TH></tr></THead>
          <tbody>
            {shifts.data.map((s) => (
              <tr key={s.id}>
                <TD><Link className="underline" href={`/pos/shifts/${s.id}`}>{s.number}</Link></TD>
                <TD>{s.location_name} · {s.register}</TD>
                <TD className="text-xs">{formatDateTime(s.opened_at)}</TD>
                <TD><Badge tone={s.status === "open" ? "info" : "neutral"}>{s.status}</Badge></TD>
                <TD className="text-right">{s.expected_cash === null ? "—" : money(s.expected_cash)}</TD>
                <TD className="text-right">{s.counted_cash === null ? "—" : money(s.counted_cash)}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </div>
  );
}

const REASONS: Record<string, string> = { bank_deposit: "Bank deposit", petty_cash: "Petty cash", float_top_up: "Float top-up", other: "Other" };

export function ShiftScreen({ id }: { id: string }) {
  const { me } = useSession();
  const qc = useQueryClient();
  const key = ["/api/v1/admin/pos/shifts", id];
  const shift = useQuery({ queryKey: key, queryFn: async ({ signal }) => (await adminApi.posShiftsRetrieve(id, { signal })).data });
  const [kind, setKind] = useState<"in" | "out">("out");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("bank_deposit");
  const [note, setNote] = useState("");
  const [counted, setCounted] = useState("");
  const done = (s: adminApi.Shift) => { qc.setQueryData(key, s); void qc.invalidateQueries({ queryKey: CTX }); };
  const cash = useMutation({
    mutationFn: async () => (await adminApi.posShiftsCashCreate(id, { kind, amount, reason: reason as adminApi.CashMovementInRequest["reason"], note })).data,
    onSuccess: (s) => { done(s); setAmount(""); setNote(""); },
  });
  const close = useMutation({ mutationFn: async () => (await adminApi.posShiftsCloseCreate(id, { counted_cash: counted })).data, onSuccess: done });
  if (shift.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (shift.isError) return <Alert variant="destructive">{errText(shift.error)}</Alert>;
  const s = shift.data;
  const r = s.report;
  const edit = can(me.permissions, "pos.shift.create") && s.status === "open";
  return (
    <div className="grid gap-6">
      <Link href="/pos/shifts" className="text-sm text-muted-foreground underline">← Shifts</Link>
      <PageHeader title={`Shift ${s.number}`} description={`${s.location_name} · ${s.register} · opened ${formatDateTime(s.opened_at)}${s.closed_at ? ` · closed ${formatDateTime(s.closed_at)}` : ""}`} />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle className="text-base">Cash drawer</CardTitle></CardHeader>
          <CardContent>
            <dl className="grid grid-cols-[1fr_auto] gap-y-1 text-sm" aria-label="Cash drawer">
              <dt>Starting float</dt><dd className="text-right">{money(s.opening_float)}</dd>
              <dt>Cash sales</dt><dd className="text-right">+{money(r.cash_sales)}</dd>
              <dt>Cash refunds</dt><dd className="text-right">−{money(r.cash_refunds)}</dd>
              <dt>Cash in</dt><dd className="text-right">+{money(r.cash_in)}</dd>
              <dt>Cash out</dt><dd className="text-right">−{money(r.cash_out)}</dd>
              <dt className="border-t border-border pt-1 font-semibold">Expected in drawer</dt><dd className="border-t border-border pt-1 text-right font-semibold" data-testid="expected-cash">{money(r.expected_cash)}</dd>
              {r.counted_cash !== null ? <><dt>Counted</dt><dd className="text-right">{money(r.counted_cash)}</dd></> : null}
              {r.variance !== null ? <><dt className="font-semibold">Over / short</dt><dd className="text-right font-semibold" data-testid="variance">{Number(r.variance) > 0 ? "+" : ""}{money(r.variance)}</dd></> : null}
            </dl>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle className="text-base">By tender ({r.sale_count} sales)</CardTitle></CardHeader>
          <CardContent>
            <Table aria-label="Totals by tender">
              <THead><tr><TH>Tender</TH><TH className="text-right">Sales</TH><TH className="text-right">Refunds</TH><TH className="text-right">Net</TH></tr></THead>
              <tbody>
                {r.tenders.map((t) => (
                  <tr key={t.method}><TD>{t.label}</TD><TD className="text-right">{money(t.sales)}</TD><TD className="text-right">{money(t.refunds)}</TD><TD className="text-right">{money(t.net)}</TD></tr>
                ))}
              </tbody>
            </Table>
          </CardContent>
        </Card>
      </div>
      {s.cash_movements.length ? (
        <Table aria-label="Cash in and out">
          <THead><tr><TH>When</TH><TH>Entry</TH><TH>Reason</TH><TH className="text-right">Amount</TH></tr></THead>
          <tbody>{s.cash_movements.map((m) => <tr key={m.id}><TD className="text-xs">{formatDateTime(m.created_at)}</TD><TD>{m.kind === "in" ? "Cash in" : "Cash out"}</TD><TD>{m.reason_label}{m.note ? ` · ${m.note}` : ""}</TD><TD className="text-right">{money(m.amount)}</TD></tr>)}</tbody>
        </Table>
      ) : null}
      {edit ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader><CardTitle className="text-base">Cash in / out</CardTitle></CardHeader>
            <CardContent>
              <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); cash.mutate(); }}>
                {cash.error ? <Alert variant="destructive">{errText(cash.error)}</Alert> : null}
                <div className="grid gap-3 md:grid-cols-3">
                  <Field label="Entry" htmlFor="cash-kind"><Select id="cash-kind" value={kind} onChange={(e) => setKind(e.target.value as "in" | "out")}><option value="out">Cash out</option><option value="in">Cash in</option></Select></Field>
                  <Field label="Reason" htmlFor="cash-reason"><Select id="cash-reason" value={reason} onChange={(e) => setReason(e.target.value)}>{Object.entries(REASONS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
                  <FormField label="Amount" name="cash-amount" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
                </div>
                <FormField label="Note (optional)" name="cash-note" value={note} onChange={(e) => setNote(e.target.value)} />
                <div><Button type="submit" variant="outline" disabled={cash.isPending || !amount}>Record</Button></div>
              </form>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-base">Close the shift</CardTitle></CardHeader>
            <CardContent>
              <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); if (window.confirm("Close this shift?")) close.mutate(); }}>
                {close.error ? <Alert variant="destructive">{errText(close.error)}</Alert> : null}
                <FormField label="Cash counted in the drawer" name="counted-cash" inputMode="decimal" value={counted} onChange={(e) => setCounted(e.target.value)} />
                <div><Button type="submit" disabled={close.isPending || counted === ""}>Close shift</Button></div>
              </form>
            </CardContent>
          </Card>
        </div>
      ) : null}
    </div>
  );
}

const REFUND_REASONS: [string, string][] = [["damaged", "Damaged"], ["wrong_item", "Wrong item"], ["not_as_described", "Not as described"], ["size_fit", "Size or fit"], ["changed_mind", "Changed mind"], ["other", "Other"]];

export function TillRefundScreen() {
  const ctx = usePosContext();
  const params = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [sale, setSale] = useState<adminApi.TillSale | null>(null);
  const [qty, setQty] = useState<Record<string, number>>({});
  const [restock, setRestock] = useState(true);
  const [reason, setReason] = useState("changed_mind");
  const [location, setLocation] = useState("");
  const shift = useCurrentShift(ctx.data, location);
  const find = useMutation({
    mutationFn: async () => (await adminApi.posTillFindRetrieve({ q: q.trim() })).data,
    onSuccess: (s) => { setSale(s); setQty({}); refund.reset(); },
  });
  const refund = useMutation({
    mutationFn: async () => (await adminApi.posSalesRefundCreate(sale!.id, {
      lines: Object.fromEntries(Object.entries(qty).filter(([, n]) => n > 0)),
      restock, reason: reason as adminApi.TillRefundInRequest["reason"], shift: shift.current?.id ?? null,
    })).data,
    onSuccess: (r) => { setSale(r.sale); setQty({}); },
  });
  if (ctx.isError) return <Alert>{errText(ctx.error)}</Alert>;
  return (
    <div className="grid max-w-3xl gap-6">
      <Link href="/pos" className="text-sm text-muted-foreground underline">← Point of sale</Link>
      <PageHeader title="Refund a sale" description="Find the in-store sale by its order or receipt number. The money goes back the way it was paid; cash comes out of your shift's drawer." />
      <form className="flex gap-2" role="search" onSubmit={(e) => { e.preventDefault(); if (q.trim()) find.mutate(); }}>
        <Input aria-label="Order or receipt number" placeholder="ORD-0001 or receipt number" value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
        <Button type="submit" variant="outline" disabled={find.isPending}>Find sale</Button>
      </form>
      {find.error ? <Alert variant="destructive">{errText(find.error)}</Alert> : null}
      {sale ? (
        <Card>
          <CardHeader><CardTitle className="text-base">{sale.number} · {sale.location} · {formatDateTime(sale.created_at)} · {money(sale.total)} by {sale.payment_method}</CardTitle></CardHeader>
          <CardContent className="grid gap-3">
            {Number(sale.refunded_total) ? <p className="text-sm">Already refunded: {money(sale.refunded_total)}</p> : null}
            <Table aria-label="Sale lines">
              <THead><tr><TH>Item</TH><TH className="text-right">Sold</TH><TH className="text-right">Refund</TH></tr></THead>
              <tbody>
                {sale.lines.map((l) => (
                  <tr key={l.id}>
                    <TD>{l.product_name}{l.variant_label ? ` (${l.variant_label})` : ""} <code className="text-xs">{l.sku}</code></TD>
                    <TD className="text-right">{l.quantity}{l.returned_quantity ? ` (${l.returned_quantity} back)` : ""}</TD>
                    <TD className="text-right">
                      <Select aria-label={`Refund quantity of ${l.sku}`} className="ml-auto w-20" value={qty[l.id] ?? 0} disabled={!l.refundable_quantity} onChange={(e) => setQty((x) => ({ ...x, [l.id]: Number(e.target.value) }))}>
                        {Array.from({ length: l.refundable_quantity + 1 }, (_, i) => <option key={i} value={i}>{i}</option>)}
                      </Select>
                    </TD>
                  </tr>
                ))}
              </tbody>
            </Table>
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Reason" htmlFor="refund-reason"><Select id="refund-reason" value={reason} onChange={(e) => setReason(e.target.value)}>{REFUND_REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
              {ctx.data ? (
                <Field label="Your till" htmlFor="refund-shop">
                  <Select id="refund-shop" value={location} onChange={(e) => setLocation(e.target.value)}>
                    <option value="">Any shop</option>
                    {ctx.data.locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
                  </Select>
                </Field>
              ) : null}
            </div>
            <p className="text-sm">{shift.current ? <>Cash is paid out of <strong>{shift.current.register}</strong> (shift {shift.current.number}).</> : "No open shift chosen."}</p>
            {shift.here.length > 1 ? (
              <Select aria-label="Shift" value={shift.current?.id ?? ""} onChange={(e) => shift.choose(e.target.value)}>
                <option value="">Choose…</option>
                {shift.here.map((s) => <option key={s.id} value={s.id}>{s.location_name} · {s.register}</option>)}
              </Select>
            ) : null}
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={restock} onChange={(e) => setRestock(e.target.checked)} /> Put the items back into stock</label>
            {refund.error ? <Alert variant="destructive">{errText(refund.error)}</Alert> : null}
            {refund.isSuccess ? <Alert variant="success">Refunded {money(refund.data.refund_amount)} ({refund.data.return_number}).</Alert> : null}
            <div><Button disabled={refund.isPending || !Object.values(qty).some((n) => n > 0)} onClick={() => refund.mutate()}>Refund</Button></div>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

export function ReceiptScreen({ id }: { id: string }) {
  const params = useSearchParams();
  const change = params.get("change");
  const [width, setWidth] = useState<"80" | "58">("80");
  const receipt = useQuery({
    queryKey: ["/api/v1/admin/pos/receipt-data", id, change],
    queryFn: async ({ signal }) => (await adminApi.posSalesReceiptDataRetrieve(id, change ? { change } : {}, { signal })).data,
  });
  if (receipt.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (receipt.isError) return <Alert variant="destructive">{errText(receipt.error)}</Alert>;
  const r = receipt.data;
  return (
    <div className="grid gap-4">
      <style>{`
        .pos-receipt { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12px; line-height: 1.35; color: #000; background: #fff; padding: 3mm; }
        .pos-receipt.w80 { width: 80mm; } .pos-receipt.w58 { width: 58mm; font-size: 10.5px; }
        .pos-receipt .row { display: flex; justify-content: space-between; gap: 6px; }
        .pos-receipt hr { border: 0; border-top: 1px dashed #000; margin: 4px 0; }
        .pos-receipt svg { width: 28mm; height: 28mm; margin: 4px auto 0; display: block; }
        @media print {
          @page { size: ${width}mm auto; margin: 0; }
          body * { visibility: hidden !important; }
          .pos-receipt, .pos-receipt * { visibility: visible !important; }
          .pos-receipt { position: absolute; left: 0; top: 0; }
        }
      `}</style>
      <div className="flex flex-wrap items-center gap-2 print:hidden">
        <Link href="/pos" className="text-sm text-muted-foreground underline">← Point of sale</Link>
        <Select aria-label="Paper width" className="w-40" value={width} onChange={(e) => setWidth(e.target.value as "80" | "58")}>
          <option value="80">80 mm paper</option>
          <option value="58">58 mm paper</option>
        </Select>
        <Button onClick={() => window.print()}>Print</Button>
      </div>
      <div className={`pos-receipt w${width} border border-border`} data-testid="receipt">
        <div style={{ textAlign: "center" }}>
          <strong style={{ fontSize: "1.2em" }}>{r.store_name}</strong>
          {r.address.map((a) => <div key={a}>{a}</div>)}
          {r.gstin ? <div>GSTIN {r.gstin}</div> : null}
        </div>
        <hr />
        <div className="row"><span>{r.invoice_number ? `Invoice ${r.invoice_number}` : `Receipt ${r.number}`}</span></div>
        <div className="row"><span>{formatDateTime(r.created_at)}</span><span>{r.number}</span></div>
        {r.register ? <div>{r.location} · {r.register}</div> : null}
        <hr />
        {r.lines.map((l, i) => (
          <div key={i}>
            <div>{l.name}{l.label ? ` (${l.label})` : ""}</div>
            <div className="row"><span>{l.quantity} × {money(l.unit_price)}{l.gst_rate !== null ? ` · GST ${Number(l.gst_rate)}%` : ""}</span><span>{money(l.line_total)}</span></div>
          </div>
        ))}
        <hr />
        <div className="row"><span>Subtotal</span><span>{money(r.subtotal)}</span></div>
        {Number(r.discount_total) ? <div className="row"><span>Discount{r.coupon_code ? ` (${r.coupon_code})` : ""}</span><span>−{money(r.discount_total)}</span></div> : null}
        <div className="row" style={{ fontWeight: 700, fontSize: "1.15em" }}><span>Total</span><span>{money(r.total)}</span></div>
        {Number(r.tax_total) ? (
          <>
            <div className="row"><span>Incl. GST</span><span>{money(r.tax_total)}</span></div>
            {Number(r.cgst) ? <div className="row"><span>  CGST</span><span>{money(r.cgst)}</span></div> : null}
            {Number(r.sgst) ? <div className="row"><span>  SGST</span><span>{money(r.sgst)}</span></div> : null}
            {Number(r.igst) ? <div className="row"><span>  IGST</span><span>{money(r.igst)}</span></div> : null}
          </>
        ) : null}
        <hr />
        {r.payments.map((p, i) => <div key={i} className="row"><span>{p.label}</span><span>{money(p.amount)}</span></div>)}
        {r.change_due !== null && Number(r.change_due) ? <div className="row"><span>Change</span><span>{money(r.change_due)}</span></div> : null}
        {Number(r.refunded_total) ? <div className="row"><span>Refunded</span><span>−{money(r.refunded_total)}</span></div> : null}
        {r.qr_svg ? (
          <>
            {/* The QR code is SVG generated by the server from the order link (no user content). */}
            <div aria-label="Order QR code" dangerouslySetInnerHTML={{ __html: r.qr_svg }} />
            <div style={{ textAlign: "center", fontSize: "0.85em" }}>Scan to see your order</div>
          </>
        ) : null}
        <div style={{ textAlign: "center", marginTop: 4 }}>Thank you!</div>
      </div>
    </div>
  );
}
