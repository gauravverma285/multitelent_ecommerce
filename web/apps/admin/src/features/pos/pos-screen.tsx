"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Button, Card, CardContent, CardHeader, CardTitle, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRef, useState } from "react";

import { formatDateTime } from "@/lib/format";

import { ShiftBar, useCurrentShift } from "./shift-screens";

const money = (v: string | number | null | undefined) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(v ?? 0));
const TENDER: Record<string, string> = { cash: "Cash", upi: "UPI", card: "Card" };
const LOC_KEY = "pos.location";

type Ticket = { variant: string; product: string; label: string; quantity: number };

function errorOf(err: unknown): { general: string | null; fields: Record<string, string> } {
  if (!(err instanceof ApiError)) return { general: err ? (err as Error).message : null, fields: {} };
  const fields = Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
  return { general: Object.keys(fields).length ? null : err.message, fields };
}

export function PosScreen() {
  const qc = useQueryClient();
  const ctx = useQuery({ queryKey: ["/api/v1/admin/pos/context"], queryFn: async ({ signal }) => (await adminApi.posContextRetrieve({ signal })).data, retry: false });
  const [picked, setLocation] = useState<string>(() => (typeof window !== "undefined" ? window.localStorage.getItem(LOC_KEY) ?? "" : ""));
  const locs = ctx.data?.locations ?? [];
  const location = locs.some((l) => l.id === picked) ? picked : (locs[0]?.id ?? "");
  const [ticket, setTicket] = useState<Ticket[]>([]);
  const [q, setQ] = useState("");
  const [results, setResults] = useState<adminApi.PosItem[] | null>(null);
  const [email, setEmail] = useState("");
  const [coupon, setCoupon] = useState("");
  const [tender, setTender] = useState<"cash" | "upi" | "card">("cash");
  const [cash, setCash] = useState("");
  const [reference, setReference] = useState("");
  const [done, setDone] = useState<adminApi.PosSale | null>(null);
  const scan = useRef<HTMLInputElement>(null);
  const shift = useCurrentShift(ctx.data, location);

  const body = { location, lines: ticket.map((t) => ({ variant: t.variant, quantity: t.quantity })), customer_email: email.trim(), coupon_code: coupon.trim() };
  const quote = useQuery({
    queryKey: ["/api/v1/admin/pos/quote", body],
    enabled: !!location && ticket.length > 0,
    queryFn: async ({ signal }) => (await adminApi.posQuoteCreate(body, { signal })).data,
    retry: false,
    placeholderData: (p) => p,
  });
  const lookup = useMutation({
    mutationFn: async (code: string) => (await adminApi.posLookupList({ q: code, location })).data,
    onSuccess: (rows) => {
      if (rows.length === 1 && rows[0]!.exact) { add(rows[0]!); setResults(null); setQ(""); }
      else setResults(rows);
    },
  });
  const charge = useMutation({
    mutationFn: async () => (await adminApi.posSalesCreate({
      ...body, shift: shift.current?.id ?? null, payment_method: tender, cash_tendered: tender === "cash" ? cash || null : null, payment_reference: tender === "cash" ? "" : reference,
    })).data,
    onSuccess: (s) => { setDone(s); void qc.invalidateQueries({ queryKey: ["/api/v1/admin/pos/recent"] }); },
  });
  const recent = useQuery({ queryKey: ["/api/v1/admin/pos/recent"], enabled: ctx.isSuccess, queryFn: async ({ signal }) => (await adminApi.posRecentList({ signal })).data });

  function add(item: adminApi.PosItem) {
    setTicket((t) => {
      const i = t.findIndex((x) => x.variant === item.variant);
      if (i >= 0) return t.map((x, j) => (j === i ? { ...x, quantity: x.quantity + 1 } : x));
      return [...t, { variant: item.variant, product: item.product, label: item.label, quantity: 1 }];
    });
    scan.current?.focus();
  }
  function reset() {
    setTicket([]); setEmail(""); setCoupon(""); setCash(""); setReference(""); setDone(null); charge.reset(); setTender("cash");
    setTimeout(() => scan.current?.focus(), 0);
  }

  if (ctx.isError) {
    const off = ctx.error instanceof ApiError && ctx.error.status === 404;
    return (
      <div className="grid gap-6">
        <PageHeader title="Point of sale" />
        <Alert>{off ? <>Point of sale is not enabled for this store. Turn it on under <Link className="underline" href="/modules">Modules</Link> (your plan must include it).</> : ctx.error.message}</Alert>
      </div>
    );
  }
  if (!ctx.data) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (!ctx.data.locations.length) {
    return <div className="grid gap-6"><PageHeader title="Point of sale" /><Alert>Add a store location under <Link className="underline" href="/inventory">Inventory</Link> first.</Alert></div>;
  }

  const qErr = errorOf(quote.error);
  const cErr = errorOf(charge.error);
  const lines = quote.data?.lines ?? [];
  const total = quote.data?.total;
  const change = tender === "cash" && cash && total ? Number(cash) - Number(total) : null;

  if (done) {
    const receipt = `/pos/receipt/${done.id}${done.change_due ? `?change=${done.change_due}` : ""}`;
    return (
      <div className="grid max-w-md gap-6">
        <PageHeader title="Sale complete" description={`${done.number} · ${done.location}`} />
        <Card>
          <CardContent className="grid gap-2 pt-6 text-lg">
            <p>Total <strong data-testid="pos-total">{money(done.total)}</strong> paid by {TENDER[done.payment_method] ?? done.payment_method}</p>
            {done.change_due ? <p data-testid="pos-change">Change due <strong>{money(done.change_due)}</strong></p> : null}
          </CardContent>
        </Card>
        <div className="flex gap-2">
          <Link className="inline-flex h-9 items-center rounded-md border border-border px-3 text-sm" href={receipt}>Print receipt</Link>
          <a className="inline-flex h-9 items-center rounded-md border border-border px-3 text-sm" href={`/api/v1/admin/pos/sales/${done.id}/receipt${done.change_due ? `?change=${done.change_due}` : ""}`} target="_blank" rel="noreferrer">Receipt PDF</a>
          <Button onClick={reset} autoFocus>New sale</Button>
        </div>
      </div>
    );
  }

  return (
    <div className="grid gap-6">
      <PageHeader title="Point of sale" description="Scan a barcode or type a SKU and press Enter. Stock is taken from the selected shop." />
      <ShiftBar ctx={ctx.data} location={location} shift={shift} />
      <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
        <div className="grid content-start gap-4">
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Shop" htmlFor="pos-loc">
              <Select id="pos-loc" value={location} onChange={(e) => { setLocation(e.target.value); window.localStorage.setItem(LOC_KEY, e.target.value); }}>
                {ctx.data.locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </Select>
            </Field>
            <form className="flex flex-1 gap-2" role="search" onSubmit={(e) => { e.preventDefault(); if (q.trim()) lookup.mutate(q.trim()); }}>
              <Input ref={scan} autoFocus aria-label="Scan or search" placeholder="Barcode, SKU or product name" value={q} onChange={(e) => setQ(e.target.value)} />
              <Button type="submit" variant="outline">Find</Button>
            </form>
          </div>
          {results ? (
            results.length ? (
              <ul aria-label="Search results" className="grid gap-1 rounded-md border border-border p-2 text-sm">
                {results.map((r) => (
                  <li key={r.variant} className="flex items-center justify-between gap-2">
                    <span>{r.product}{r.label ? ` (${r.label})` : ""} <span className="text-xs text-muted-foreground">{r.sku} · {r.available === null ? "not tracked" : `${r.available} here`}</span></span>
                    <span className="flex items-center gap-2">{money(r.price)}<Button size="sm" variant="outline" onClick={() => { add(r); setResults(null); setQ(""); }}>Add {r.sku}</Button></span>
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-muted-foreground">Nothing found for “{q}”.</p>
          ) : null}
          {ticket.length ? (
            <Table aria-label="Ticket">
              <THead><tr><TH>Item</TH><TH className="text-center">Qty</TH><TH className="text-right">Amount</TH><TH><span className="sr-only">Remove</span></TH></tr></THead>
              <tbody>
                {ticket.map((t) => {
                  const ln = lines.find((l) => l.variant === t.variant);
                  const short = ln && ln.available !== null && ln.available < t.quantity;
                  return (
                    <tr key={t.variant}>
                      <TD>{t.product}{t.label ? ` (${t.label})` : ""}{short ? <span className="block text-xs text-red-700">Only {ln!.available} at this shop</span> : null}</TD>
                      <TD className="whitespace-nowrap text-center">
                        <Button size="sm" variant="outline" aria-label={`One less ${t.product}`} onClick={() => setTicket((x) => x.flatMap((y) => (y.variant === t.variant ? (y.quantity > 1 ? [{ ...y, quantity: y.quantity - 1 }] : []) : [y])))}>−</Button>
                        <span className="mx-2 tabular-nums">{t.quantity}</span>
                        <Button size="sm" variant="outline" aria-label={`One more ${t.product}`} onClick={() => setTicket((x) => x.map((y) => (y.variant === t.variant ? { ...y, quantity: y.quantity + 1 } : y)))}>+</Button>
                      </TD>
                      <TD className="text-right tabular-nums">{ln ? money(ln.line_total) : "…"}</TD>
                      <TD className="text-right"><Button size="sm" variant="outline" onClick={() => setTicket((x) => x.filter((y) => y.variant !== t.variant))}>Remove</Button></TD>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          ) : <p className="rounded-md border border-dashed border-border p-6 text-center text-sm text-muted-foreground">The ticket is empty. Scan an item to start.</p>}
          {recent.data?.length ? (
            <Card>
              <CardHeader><CardTitle className="text-base">Recent sales</CardTitle></CardHeader>
              <CardContent>
                <Table aria-label="Recent sales">
                  <tbody>{recent.data.slice(0, 8).map((s) => (
                    <tr key={s.id}><TD><Link className="underline" href={`/orders/${s.id}`}>{s.number}</Link></TD><TD className="text-xs">{formatDateTime(s.created_at)} · {s.location}</TD><TD className="text-xs">{TENDER[s.payment_method] ?? s.payment_method}</TD><TD className="text-right">{money(s.total)}</TD><TD className="text-right"><Link className="text-xs underline" href={`/pos/receipt/${s.id}`}>Receipt</Link></TD></tr>
                  ))}</tbody>
                </Table>
              </CardContent>
            </Card>
          ) : null}
        </div>
        <aside className="grid content-start gap-4 rounded-lg border border-border p-5" aria-label="Payment">
          <FormField label="Customer email (optional)" name="pos-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} error={qErr.fields.customer_email} />
          <FormField label="Discount code (optional)" name="pos-coupon" className="uppercase" value={coupon} onChange={(e) => setCoupon(e.target.value)} error={qErr.fields.coupon_code} />
          <div className="grid gap-1 text-sm">
            <div className="flex justify-between"><span>Subtotal</span><span className="tabular-nums">{money(quote.data?.subtotal ?? 0)}</span></div>
            {Number(quote.data?.discount_total) ? <div className="flex justify-between text-green-700"><span>Discount{quote.data?.coupon ? ` (${quote.data.coupon})` : ""}</span><span>−{money(quote.data?.discount_total)}</span></div> : null}
            <div className="flex justify-between border-t border-border pt-2 text-xl font-semibold"><span>Total</span><span className="tabular-nums" data-testid="pos-quote-total">{money(total ?? 0)}</span></div>
          </div>
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">Paid by</legend>
            <div className="flex gap-2">
              {(["cash", "upi", "card"] as const).map((m) => (
                <label key={m} className="flex items-center gap-1 text-sm"><input type="radio" name="tender" checked={tender === m} onChange={() => setTender(m)} />{TENDER[m]}</label>
              ))}
            </div>
          </fieldset>
          {tender === "cash" ? (
            <>
              <FormField label="Cash received" name="pos-cash" inputMode="decimal" value={cash} onChange={(e) => setCash(e.target.value)} error={cErr.fields.cash_tendered} />
              {change !== null && change >= 0 ? <p className="text-sm">Change due: <strong>{money(change)}</strong></p> : null}
            </>
          ) : (
            <FormField label={tender === "upi" ? "UPI reference (optional)" : "Terminal approval code (optional)"} name="pos-ref" value={reference} onChange={(e) => setReference(e.target.value)} />
          )}
          {tender === "card" ? <p className="text-xs text-muted-foreground">Take the card on your terminal. Never type card numbers here.</p> : null}
          {qErr.general ? <Alert variant="destructive">{qErr.general}</Alert> : null}
          {cErr.general ? <Alert variant="destructive">{cErr.general}</Alert> : null}
          {ctx.data.require_shift && !shift.current ? <Alert>Open a shift on this till to take payments.</Alert> : null}
          <Button size="lg" disabled={!ticket.length || !quote.data || quote.isError || charge.isPending || (ctx.data.require_shift && !shift.current)} onClick={() => charge.mutate()}>
            {charge.isPending ? "Charging…" : `Charge ${money(total ?? 0)}`}
          </Button>
          {ticket.length ? <Button variant="outline" onClick={reset}>Clear ticket</Button> : null}
        </aside>
      </div>
    </div>
  );
}
