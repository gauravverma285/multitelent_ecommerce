"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead, Textarea, cn } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import { OrderWhatsAppCard } from "@/features/integrations/whatsapp";

import { CourierShipForm, DeliveryProblemsView, ShipmentCard, useStoreCouriers } from "./courier";
import { GoLiveChecklist, SettlementsView } from "./settlements";

const P = "/api/v1/admin/orders";
const can = (perms: readonly string[], p: string) => perms.includes(p);

export const STATUS: Record<string, { label: string; tone: "neutral" | "success" | "warning" | "danger" | "info" }> = {
  pending_payment: { label: "Awaiting payment", tone: "warning" },
  confirmed: { label: "Confirmed", tone: "info" },
  processing: { label: "Processing", tone: "info" },
  packed: { label: "Packed", tone: "info" },
  partially_fulfilled: { label: "Partially shipped", tone: "info" },
  shipped: { label: "Shipped", tone: "info" },
  out_for_delivery: { label: "Out for delivery", tone: "info" },
  delivered: { label: "Delivered", tone: "success" },
  cancelled: { label: "Cancelled", tone: "neutral" },
  returned: { label: "Returned", tone: "warning" },
  refunded: { label: "Refunded", tone: "neutral" },
};

/** Valid manual next steps (the server enforces the same state machine). */
const NEXT: Record<string, string[]> = {
  confirmed: ["processing", "packed"],
  processing: ["packed"],
  packed: ["processing"],
  shipped: ["out_for_delivery", "delivered"],
  out_for_delivery: ["delivered"],
};

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? `${f[0]}: ${f[1].join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

const money = (v: string | number | null | undefined, currency = "INR") =>
  v === null || v === undefined ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency }).format(Number(v));

export function OrdersNav() {
  const { me } = useSession();
  const path = usePathname();
  const tabs = [
    { href: "/orders", label: "Orders", p: "orders.order.view", exact: true },
    { href: "/orders/returns", label: "Returns", p: "orders.return.view" },
    { href: "/orders/delivery-problems", label: "Delivery problems", p: "orders.order.view" },
    { href: "/orders/reviews", label: "Reviews", p: "orders.review.view" },
    { href: "/orders/settings", label: "Payments & shipping", p: "payments.settings.manage_settings" },
    { href: "/orders/settlements", label: "Settlements", p: "payments.settlement.view" },
    { href: "/orders/shipping-zones", label: "Shipping zones", p: "orders.settings.manage_settings" },
  ];
  return (
    <nav aria-label="Orders" className="flex flex-wrap gap-1 border-b border-border">
      {tabs.filter((t) => can(me.permissions, t.p)).map((t) => {
        const active = t.exact ? path === t.href || /^\/orders\/[0-9a-f-]{36}/.test(path) : path.startsWith(t.href);
        return (
          <Link key={t.href} href={t.href} aria-current={active ? "page" : undefined}
            className={cn("-mb-px border-b-2 px-3 py-2 text-sm", active ? "border-primary font-medium" : "border-transparent text-muted-foreground hover:text-foreground")}>
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function OrdersScreen() {
  const { me } = useSession();
  const qc = useQueryClient();
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const params = { status: status || undefined, q: search || undefined, page };
  const orders = useQuery({ queryKey: [P, params], queryFn: async ({ signal }) => (await adminApi.ordersList(params, { signal })).data, placeholderData: (p) => p });
  const bulk = useMutation({
    mutationFn: async (to: string) => (await adminApi.ordersBulkStatusCreate({ ids: [...selected], status: to as adminApi.BulkStatusRequest["status"] })).data,
    onSuccess: () => { setSelected(new Set()); void qc.invalidateQueries({ queryKey: [P] }); },
  });
  const rows = orders.data?.results ?? [];
  const pages = Math.max(1, Math.ceil((orders.data?.count ?? 0) / 25));
  return (
    <div className="grid gap-6">
      <OrdersNav />
      <PageHeader title="Orders" description="Every order placed in your store. Open one to ship, cancel or refund it."
        actions={can(me.permissions, "orders.order.create") ? <Button asChild><Link href="/orders/new">New order</Link></Button> : undefined} />
      <div className="flex flex-wrap gap-2">
        <form role="search" className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setSearch(q.trim()); setPage(1); }}>
          <Input aria-label="Search orders" placeholder="Order number, email, name or SKU" className="w-72" value={q} onChange={(e) => setQ(e.target.value)} />
          <Button type="submit" variant="outline">Search</Button>
        </form>
        <Select aria-label="Status" className="w-52" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="">All statuses</option>
          {Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </Select>
      </div>
      {selected.size && can(me.permissions, "orders.order.edit") ? (
        <div role="toolbar" aria-label="Bulk actions" className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm">
          <span>{selected.size} selected</span>
          <Button size="sm" variant="outline" onClick={() => bulk.mutate("processing")}>Mark processing</Button>
          <Button size="sm" variant="outline" onClick={() => bulk.mutate("packed")}>Mark packed</Button>
        </div>
      ) : null}
      {bulk.data ? <Alert variant={bulk.data.skipped.length ? "default" : "success"}>{bulk.data.updated.length} updated{bulk.data.skipped.length ? `, ${bulk.data.skipped.length} skipped (not allowed in their current status)` : ""}.</Alert> : null}
      {orders.data && rows.length === 0 ? <EmptyState>No orders found.</EmptyState> : null}
      {rows.length ? (
        <Table>
          <THead><tr><TH className="w-8"><span className="sr-only">Select</span></TH><TH>Order</TH><TH>Date</TH><TH>Customer</TH><TH>Status</TH><TH>Payment</TH><TH className="text-right">Total</TH></tr></THead>
          <tbody>
            {rows.map((o) => (
              <tr key={o.id}>
                <TD><input type="checkbox" aria-label={`Select ${o.number}`} checked={selected.has(o.id)} onChange={(e) => setSelected((s) => { const n = new Set(s); if (e.target.checked) n.add(o.id); else n.delete(o.id); return n; })} /></TD>
                <TD><Link className="font-medium hover:underline" href={`/orders/${o.id}`}>{o.number}</Link></TD>
                <TD className="whitespace-nowrap text-xs">{formatDateTime(o.created_at)}</TD>
                <TD>{o.customer_name}{o.is_guest ? <Badge tone="neutral" className="ml-2">Guest</Badge> : null}<span className="block text-xs text-muted-foreground">{o.email}</span></TD>
                <TD><Badge tone={STATUS[o.status]?.tone ?? "neutral"}>{STATUS[o.status]?.label ?? o.status}</Badge></TD>
                <TD className="text-xs">{o.channel === "pos" ? `In store (${o.payment_method.toUpperCase()})` : o.payment_method === "cod" ? "COD" : o.payment_method === "offline" ? "Paid offline" : o.payment_method === "credit" ? "Exchange credit" : o.payment_method === "gift_card" ? "Gift card" : "Online"}{o.channel === "manual" ? " · by staff" : o.channel === "exchange" ? " · exchange" : o.channel === "gift_card" ? " · gift card sale" : ""} · {o.payment_status.replace(/_/g, " ")}</TD>
                <TD className="text-right">{money(o.total, o.currency)}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
      {pages > 1 ? (
        <nav aria-label="Pagination" className="flex items-center gap-2 text-sm">
          <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
          <span>Page {page} of {pages}</span>
          <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</Button>
        </nav>
      ) : null}
    </div>
  );
}

export function OrderScreen({ id }: { id: string }) {
  const { me } = useSession();
  const qc = useQueryClient();
  const key = [P, id];
  const order = useQuery({ queryKey: key, queryFn: async ({ signal }) => (await adminApi.ordersRetrieve(id, { signal })).data });
  const set = (o: adminApi.AdminOrderDetail) => { qc.setQueryData(key, o); void qc.invalidateQueries({ queryKey: [P], exact: false }); };
  const status = useMutation({ mutationFn: async (to: string) => (await adminApi.ordersStatusCreate(id, { status: to as adminApi.StatusWriteRequest["status"] })).data, onSuccess: set });
  const cancel = useMutation({ mutationFn: async (reason: string) => (await adminApi.ordersCancelCreate(id, { reason })).data, onSuccess: set });
  const shipStatus = useMutation({ mutationFn: async (v: { sid: string; status: "out_for_delivery" | "delivered" }) => (await adminApi.ordersShipmentsPartialUpdate(id, v.sid, { status: v.status })).data, onSuccess: set });
  if (order.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (order.isError) return <Alert variant="destructive">{order.error.message}</Alert>;
  const o = order.data;
  const edit = can(me.permissions, "orders.order.edit");
  const a = o.shipping_address as Record<string, string>;
  const err = status.error ?? cancel.error ?? shipStatus.error;
  const shippable = o.lines.filter((l) => l.requires_shipping && l.shipped_quantity < l.quantity - l.cancelled_quantity);
  const canShip = edit && shippable.length > 0 && ["confirmed", "processing", "packed", "partially_fulfilled"].includes(o.status);
  return (
    <div className="grid gap-6">
      <OrdersNav />
      <div>
        <Link href="/orders" className="text-sm text-muted-foreground underline">← Orders</Link>
        <PageHeader
          title={`Order ${o.number}`}
          description={<>{formatDateTime(o.created_at)} · <Badge tone={STATUS[o.status]?.tone ?? "neutral"}>{STATUS[o.status]?.label ?? o.status}</Badge> · {o.payment_status_label}</>}
          actions={<>
            <a className="inline-flex h-9 items-center rounded-md border border-border px-3 text-sm" href={`/api/v1/admin/orders/${o.id}/invoice`}>Invoice PDF</a>
            <a className="inline-flex h-9 items-center rounded-md border border-border px-3 text-sm" href={`/api/v1/admin/orders/${o.id}/packing-slip`}>Packing slip</a>
          </>}
        />
      </div>
      {o.exchange_for ? <Alert>Replacement for items returned from order {o.exchange_for}. Its exchange credit came from that order&apos;s payment.</Alert> : null}
      {err ? <Alert variant="destructive">{errText(err)}</Alert> : null}
      {edit ? (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Order actions">
          {(NEXT[o.status] ?? []).map((s) => (
            <Button key={s} variant="outline" disabled={status.isPending} onClick={() => status.mutate(s)}>Mark {STATUS[s]?.label.toLowerCase()}</Button>
          ))}
          {["pending_payment", "confirmed", "processing", "packed"].includes(o.status) ? (
            <Button variant="outline" disabled={cancel.isPending} onClick={() => { const r = window.prompt("Reason for cancelling (shown to the customer)", "Out of stock"); if (r !== null) cancel.mutate(r); }}>Cancel order</Button>
          ) : null}
        </div>
      ) : null}
      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader><CardTitle className="text-base">Items</CardTitle></CardHeader>
            <CardContent>
              <Table aria-label="Order items">
                <THead><tr><TH>Item</TH><TH className="text-right">Qty</TH><TH className="text-right">Shipped</TH><TH className="text-right">Returned</TH><TH className="text-right">Cancelled</TH><TH className="text-right">Total</TH></tr></THead>
                <tbody>
                  {o.lines.map((l) => (
                    <tr key={l.id}>
                      <TD>{l.product_name}{l.variant_label ? ` (${l.variant_label})` : ""}<span className="block text-xs text-muted-foreground">{l.sku}{l.requires_shipping ? "" : " · no shipping"}</span>
                        {l.customization.map((c) => <span key={c.label} className="block text-xs">{c.label}: {c.value}</span>)}</TD>
                      <TD className="text-right">{l.quantity}</TD><TD className="text-right">{l.shipped_quantity}</TD><TD className="text-right">{l.returned_quantity}</TD><TD className="text-right">{l.cancelled_quantity}</TD>
                      <TD className="text-right">{money(l.line_total, o.currency)}</TD>
                    </tr>
                  ))}
                </tbody>
              </Table>
              <div className="ml-auto mt-3 grid w-60 gap-1 text-sm">
                <div className="flex justify-between"><span>Subtotal</span><span>{money(o.subtotal, o.currency)}</span></div>
                {Number(o.discount_total) - Number(o.points_discount) > 0 ? <div className="flex justify-between"><span>Discount{o.coupon_code ? ` (${o.coupon_code})` : ""}</span><span>−{money(Number(o.discount_total) - Number(o.points_discount), o.currency)}</span></div> : null}
                {o.points_redeemed ? <div className="flex justify-between"><span>Points ({o.points_redeemed})</span><span data-testid="order-points">−{money(o.points_discount, o.currency)}</span></div> : null}
                <div className="flex justify-between"><span>Shipping</span><span>{money(o.shipping_total, o.currency)}</span></div>
                <div className="flex justify-between font-semibold"><span>Total</span><span>{money(o.total, o.currency)}</span></div>
                {o.seller_gstin ? <div className="flex justify-between text-muted-foreground"><span>Includes GST</span><span>{money(o.tax_total, o.currency)}</span></div> : null}
                {Number(o.cancelled_total) ? <div className="flex justify-between"><span>Cancelled items</span><span>−{money(o.cancelled_total, o.currency)}</span></div> : null}
                {Number(o.cancelled_total) ? <div className="flex justify-between font-semibold"><span>Amount due</span><span>{money(o.amount_due, o.currency)}</span></div> : null}
                {(o.gift_cards ?? []).map((g, i) => (
                  <div key={`gc${i}`} className="flex justify-between text-muted-foreground" data-testid="order-gift-card"><span>Gift card •••• {g.last4}</span><span>{money(g.amount, o.currency)}</span></div>
                ))}
                {Number(o.refunded_total) ? <div className="flex justify-between"><span>Refunded</span><span>{money(o.refunded_total, o.currency)}</span></div> : null}
              </div>
              {o.seller_gstin ? (
                <p className="mt-2 text-right text-xs text-muted-foreground">
                  {o.invoice_number ? `Tax invoice ${o.invoice_number}` : "Tax invoice number is given when the order is confirmed"}
                  {` · place of supply ${o.place_of_supply}`}{o.buyer_gstin ? ` · buyer GSTIN ${o.buyer_gstin}` : ""}
                </p>
              ) : null}
            </CardContent>
          </Card>
          {canShip ? <ShipChoices order={o} onDone={set} canUseCouriers={can(me.permissions, "integrations.account.manage_settings")} /> : null}
          {o.shipments.length ? (
            <Card>
              <CardHeader><CardTitle className="text-base">Shipments</CardTitle></CardHeader>
              <CardContent className="grid gap-2 text-sm">
                {o.shipments.map((s) => (
                  <ShipmentCard key={s.id} order={o} s={s} edit={edit} onDone={set} onManual={(st) => shipStatus.mutate({ sid: s.id, status: st })} />
                ))}
              </CardContent>
            </Card>
          ) : null}
          <Card>
            <CardHeader><CardTitle className="text-base">Timeline</CardTitle></CardHeader>
            <CardContent className="grid gap-3">
              <ol aria-label="Timeline" className="grid gap-2 border-l border-border pl-4 text-sm">
                {o.events.map((e, i) => (
                  <li key={i}><span className="text-xs text-muted-foreground">{formatDateTime(e.created_at)}</span> · {e.message}{e.is_internal ? <Badge className="ml-2">internal</Badge> : null}</li>
                ))}
              </ol>
              {edit ? <NoteForm id={o.id} onDone={set} /> : null}
            </CardContent>
          </Card>
        </div>
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader><CardTitle className="text-base">Customer</CardTitle></CardHeader>
            <CardContent className="grid gap-1 text-sm">
              <p>{a.full_name}</p><p className="text-muted-foreground">{o.email}<br />{o.phone}</p>
              <p className="pt-2">{a.line1}{a.line2 ? `, ${a.line2}` : ""}<br />{a.city}, {a.state} {a.postal_code}</p>
              {o.customer_note ? <p className="pt-2"><strong>Note:</strong> {o.customer_note}</p> : null}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-base">Payments</CardTitle></CardHeader>
            <CardContent className="grid gap-2 text-sm">
              {o.payments.map((p, i) => (
                <p key={i}>{p.method === "cod" ? "Cash on delivery" : p.method === "offline" ? "Paid offline" : p.method === "credit" ? "Exchange credit" : p.method === "gift_card" ? "Gift card" : "Online"} · {p.status.replace(/_/g, " ")} · {money(p.amount, o.currency)}
                  {p.simulated ? <Badge className="ml-2" tone="warning">simulated</Badge> : null}
                  {p.provider_payment_id ? <span className="block text-xs text-muted-foreground">{p.method === "gift_card" ? `Card ending ${p.provider_payment_id}` : p.provider_payment_id}</span> : null}</p>
              ))}
              {can(me.permissions, "orders.order.refund") && ["paid", "partially_paid", "partially_refunded"].includes(o.payment_status) ? <RefundForm order={o} onDone={set} /> : null}
            </CardContent>
          </Card>
          {o.installments.length ? <InstallmentsCard order={o} canEdit={edit} onDone={set} /> : null}
          {can(me.permissions, "whatsapp.message.view") ? <OrderWhatsAppCard order={o.id} /> : null}
        </div>
      </div>
    </div>
  );
}

/** Ship by courier (when the store has a courier account) or enter a shipment by hand. */
function ShipChoices({ order, onDone, canUseCouriers }: { order: adminApi.AdminOrderDetail; onDone: (o: adminApi.AdminOrderDetail) => void; canUseCouriers: boolean }) {
  const couriers = useStoreCouriers(canUseCouriers);
  const [manual, setManual] = useState(false);
  const accounts = couriers.data ?? [];
  if (!accounts.length || manual) {
    return (
      <>
        <ShipForm order={order} onDone={onDone} />
        {accounts.length ? <Button variant="ghost" size="sm" className="justify-self-start" onClick={() => setManual(false)}>Ship with a courier instead</Button> : null}
      </>
    );
  }
  return (
    <>
      <CourierShipForm order={order} accounts={accounts} onDone={onDone} />
      <Button variant="ghost" size="sm" className="justify-self-start" onClick={() => setManual(true)}>Enter a shipment by hand instead</Button>
    </>
  );
}

function ShipForm({ order, onDone }: { order: adminApi.AdminOrderDetail; onDone: (o: adminApi.AdminOrderDetail) => void }) {
  const left = (l: (typeof order.lines)[number]) => l.quantity - l.cancelled_quantity - l.shipped_quantity;
  const open = order.lines.filter((l) => l.requires_shipping && left(l) > 0);
  const [qty, setQty] = useState<Record<string, number>>(Object.fromEntries(open.map((l) => [l.id, left(l)])));
  const [carrier, setCarrier] = useState("");
  const [tracking, setTracking] = useState("");
  const [url, setUrl] = useState("");
  const ship = useMutation({
    mutationFn: async () => (await adminApi.ordersShipmentsCreate(order.id, { lines: qty, carrier, tracking_number: tracking, tracking_url: url })).data,
    onSuccess: onDone,
  });
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Ship items</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); ship.mutate(); }}>
          {ship.error ? <Alert variant="destructive">{errText(ship.error)}</Alert> : null}
          {open.map((l) => (
            <label key={l.id} className="flex items-center justify-between gap-3 text-sm">
              <span>{l.product_name}{l.variant_label ? ` (${l.variant_label})` : ""}</span>
              <Input type="number" min={0} max={left(l)} className="w-24" aria-label={`Ship quantity of ${l.sku}`}
                value={qty[l.id] ?? 0} onChange={(e) => setQty((s) => ({ ...s, [l.id]: Number(e.target.value) }))} />
            </label>
          ))}
          <div className="grid gap-3 md:grid-cols-3">
            <FormField label="Carrier" name="ship-carrier" value={carrier} onChange={(e) => setCarrier(e.target.value)} />
            <FormField label="Tracking number" name="ship-tracking" value={tracking} onChange={(e) => setTracking(e.target.value)} />
            <FormField label="Tracking link (https)" name="ship-url" value={url} onChange={(e) => setUrl(e.target.value)} />
          </div>
          <div><Button type="submit" disabled={ship.isPending}>Create shipment</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}

function NoteForm({ id, onDone }: { id: string; onDone: (o: adminApi.AdminOrderDetail) => void }) {
  const [message, setMessage] = useState("");
  const [internal, setInternal] = useState(true);
  const add = useMutation({ mutationFn: async () => (await adminApi.ordersNotesCreate(id, { message, internal })).data, onSuccess: (o) => { setMessage(""); onDone(o); } });
  return (
    <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
      <Field label="Add a note" htmlFor="order-note"><Textarea id="order-note" value={message} onChange={(e) => setMessage(e.target.value)} /></Field>
      <div className="flex items-center gap-3 text-sm">
        <label className="flex items-center gap-2"><input type="checkbox" checked={internal} onChange={(e) => setInternal(e.target.checked)} /> Staff only (the customer does not see it)</label>
        <Button type="submit" size="sm" disabled={!message.trim() || add.isPending}>Add note</Button>
      </div>
    </form>
  );
}

function RefundForm({ order, onDone }: { order: adminApi.AdminOrderDetail; onDone: (o: adminApi.AdminOrderDetail) => void }) {
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const refund = useMutation({ mutationFn: async () => (await adminApi.ordersRefundCreate(order.id, { amount, reason })).data, onSuccess: (o) => { setAmount(""); onDone(o); } });
  return (
    <form className="grid gap-2 border-t border-border pt-3" onSubmit={(e) => { e.preventDefault(); if (window.confirm(`Refund ${amount}?`)) refund.mutate(); }}>
      {refund.error ? <Alert variant="destructive">{errText(refund.error)}</Alert> : null}
      <FormField label="Refund amount" name="refund-amount" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
      <FormField label="Reason" name="refund-reason" value={reason} onChange={(e) => setReason(e.target.value)} />
      <Button type="submit" size="sm" variant="outline" disabled={!amount || refund.isPending}>Refund</Button>
    </form>
  );
}

/** Phase 12: the deposit / balance schedule of an order, with the balance actions. */
function InstallmentsCard({ order, canEdit, onDone }: { order: adminApi.AdminOrderDetail; canEdit: boolean; onDone: (o: adminApi.AdminOrderDetail) => void }) {
  const [method, setMethod] = useState("");
  const [reference, setReference] = useState("");
  const [sent, setSent] = useState(false);
  const offline = useMutation({ mutationFn: async () => (await adminApi.ordersBalancePaidOfflineCreate(order.id, { method, reference })).data, onSuccess: onDone });
  const remind = useMutation({ mutationFn: async () => (await adminApi.ordersBalanceRemindCreate(order.id)).data, onSuccess: (o) => { setSent(true); onDone(o); } });
  const due = order.installments.find((i) => i.kind === "balance" && i.status === "due");
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Payment schedule</CardTitle></CardHeader>
      <CardContent className="grid gap-2 text-sm">
        <ul aria-label="Payment schedule" className="grid gap-1">
          {order.installments.map((i) => (
            <li key={i.id} className="flex justify-between gap-2">
              <span>{i.kind === "deposit" ? "Deposit" : "Balance"} · {i.status}</span><span>{money(i.amount, order.currency)}</span>
            </li>
          ))}
        </ul>
        {due && canEdit && order.payment_status === "partially_paid" ? (
          <div className="grid gap-2 border-t border-border pt-3">
            {offline.error ?? remind.error ? <Alert variant="destructive">{errText(offline.error ?? remind.error)}</Alert> : null}
            {sent ? <Alert variant="success">Reminder sent.</Alert> : null}
            <Button size="sm" variant="outline" disabled={remind.isPending} onClick={() => remind.mutate()}>Email a reminder to pay the balance</Button>
            <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); if (window.confirm(`Record ${money(due.amount, order.currency)} as paid?`)) offline.mutate(); }}>
              <FormField label="Balance paid by" name="balance-method" placeholder="UPI, bank transfer, cash…" value={method} onChange={(e) => setMethod(e.target.value)} />
              <FormField label="Reference (optional)" name="balance-reference" value={reference} onChange={(e) => setReference(e.target.value)} />
              <Button type="submit" size="sm" variant="outline" disabled={!method.trim() || offline.isPending}>Record balance as paid</Button>
            </form>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function ExchangeChooser({ ret, onDone }: { ret: adminApi.Return; onDone: (r: adminApi.Return) => void }) {
  const options = useQuery({ queryKey: ["/api/v1/admin/returns", ret.id, "exchange-options"], queryFn: async ({ signal }) => (await adminApi.returnsExchangeOptionsList(ret.id, { signal })).data });
  const first = ret.exchange_items[0];
  const [variant, setVariant] = useState(first ? String(first.variant) : "");
  const [quantity, setQuantity] = useState(first?.quantity ?? 1);
  const save = useMutation({
    mutationFn: async () => (await adminApi.returnsApproveCreate(ret.id, { resolution: "exchange", exchange_items: [{ variant, quantity }] })).data,
    onSuccess: onDone,
  });
  return (
    <form className="grid gap-2 rounded-md border p-3 text-sm" aria-label={`Exchange for ${ret.number}`} onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      {save.error ? <Alert variant="destructive">{errText(save.error)}</Alert> : null}
      <label className="grid gap-1">
        <span className="font-medium">Replacement item</span>
        <Select aria-label="Replacement item" value={variant} onChange={(e) => setVariant(e.target.value)} required>
          <option value="">Choose…</option>
          {(options.data ?? []).map((o) => (
            <option key={String(o.variant)} value={String(o.variant)} disabled={o.available === 0}>
              {o.product}{o.label ? ` (${o.label})` : ""} · {o.price}{o.available === null ? "" : o.available === 0 ? " · out of stock" : ` · ${o.available} in stock`}
            </option>
          ))}
        </Select>
      </label>
      <FormField label="Quantity" name={`exchange-qty-${ret.id}`} type="number" min={1} max={99} value={quantity} onChange={(e) => setQuantity(Number(e.target.value))} />
      <p className="text-xs text-muted-foreground">The item is reserved now and priced at today&apos;s price. The returned items&apos; value pays for it; the customer pays any difference before it ships, or gets the rest refunded when the items come back.</p>
      <div><Button type="submit" size="sm" disabled={!variant || save.isPending}>Approve as exchange</Button></div>
    </form>
  );
}

export function ReturnsScreen() {
  const { me } = useSession();
  const qc = useQueryClient();
  const [status, setStatus] = useState("requested");
  const [choosing, setChoosing] = useState<string | null>(null);
  const [done, setDone] = useState<adminApi.Return | null>(null);
  const list = useQuery({ queryKey: ["/api/v1/admin/returns", status], queryFn: async ({ signal }) => (await adminApi.returnsList({ status: status || undefined }, { signal })).data });
  const act = useMutation({
    mutationFn: async (v: { id: string; action: "approve" | "reject" | "receive" | "refund" | "cancel_exchange" }) => {
      if (v.action === "approve") return (await adminApi.returnsApproveCreate(v.id, {})).data;
      if (v.action === "reject") return (await adminApi.returnsRejectCreate(v.id, { note: window.prompt("Why? (shown to the customer)") ?? "" })).data;
      if (v.action === "receive") return (await adminApi.returnsReceiveCreate(v.id, { restock: true })).data;
      if (v.action === "cancel_exchange") return (await adminApi.returnsCancelExchangeCreate(v.id, { reason: window.prompt("Why? (shown to the customer)") ?? "" })).data;
      return (await adminApi.returnsRefundCreate(v.id, {})).data;
    },
    onSuccess: (r) => { setDone(r); qc.invalidateQueries({ queryKey: ["/api/v1/admin/returns"] }); },
  });
  const approve = can(me.permissions, "orders.return.approve");
  return (
    <div className="grid gap-6">
      <OrdersNav />
      <PageHeader title="Returns" description="Approve a request, receive the items (they go back into stock), then refund. Or settle it as an exchange for another size or colour." />
      <Select aria-label="Return status" className="w-48" value={status} onChange={(e) => setStatus(e.target.value)}>
        {["requested", "approved", "received", "refunded", "exchanged", "rejected", "cancelled", ""].map((s) => <option key={s} value={s}>{s || "All"}</option>)}
      </Select>
      {act.error ? <Alert variant="destructive">{errText(act.error)}</Alert> : null}
      {done ? (
        <Alert variant="success">
          Return {done.number} is now {done.status}.
          {done.replacement_order ? ` Replacement order ${done.replacement_order}.` : ""}
          {done.refund_amount ? ` Refunded ${done.refund_amount}.` : ""}
        </Alert>
      ) : null}
      {list.data && list.data.results.length === 0 ? <EmptyState>No returns here.</EmptyState> : null}
      {list.data?.results.length ? (
        <Table>
          <THead><tr><TH>Return</TH><TH>Order</TH><TH>Items</TH><TH>Reason</TH><TH>Status</TH><TH><span className="sr-only">Actions</span></TH></tr></THead>
          <tbody>
            {list.data.results.map((r) => (
              <tr key={r.id}>
                <TD className="font-medium">{r.number}</TD>
                <TD>{r.order_number}</TD>
                <TD className="text-xs">
                  {r.lines.map((l) => `${l.quantity} × ${l.product_name}`).join(", ")}
                  {r.resolution === "exchange" ? (
                    <span className="block font-medium">
                      Exchange for {r.exchange_items.map((i) => `${i.quantity} × ${i.product}${i.label ? ` (${i.label})` : ""}`).join(", ") || "…"}
                      {r.replacement_order ? ` · replacement ${r.replacement_order}` : ""}
                      {r.exchange_credit ? ` · credit ${r.exchange_credit}` : ""}
                    </span>
                  ) : null}
                  {r.customer_note ? <span className="block">“{r.customer_note}”</span> : null}
                  {approve && choosing === r.id ? <ExchangeChooser ret={r} onDone={(x) => { setChoosing(null); setDone(x); qc.invalidateQueries({ queryKey: ["/api/v1/admin/returns"] }); }} /> : null}
                </TD>
                <TD>{r.reason.replace(/_/g, " ")}</TD>
                <TD><Badge>{r.status}</Badge></TD>
                <TD className="flex flex-wrap gap-1">
                  {approve && r.status === "requested" ? (
                    <>
                      <Button size="sm" variant="outline" onClick={() => act.mutate({ id: r.id, action: "approve" })}>Approve {r.number}</Button>
                      <Button size="sm" variant="ghost" onClick={() => setChoosing(choosing === r.id ? null : r.id)}>{r.resolution === "exchange" ? "Change item" : "Offer an exchange"}</Button>
                      <Button size="sm" variant="ghost" onClick={() => act.mutate({ id: r.id, action: "reject" })}>Reject</Button>
                    </>
                  ) : null}
                  {approve && r.status === "approved" ? <Button size="sm" variant="outline" onClick={() => act.mutate({ id: r.id, action: "receive" })}>Receive {r.number}</Button> : null}
                  {approve && r.status === "approved" && r.resolution === "exchange" ? <Button size="sm" variant="ghost" onClick={() => act.mutate({ id: r.id, action: "cancel_exchange" })}>Cancel exchange</Button> : null}
                  {can(me.permissions, "orders.order.refund") && r.status === "received" ? <Button size="sm" variant="outline" onClick={() => act.mutate({ id: r.id, action: "refund" })}>Refund {r.number}</Button> : null}
                </TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </div>
  );
}

export function DeliveryProblemsScreen() {
  return (
    <div className="grid gap-6">
      <OrdersNav />
      <DeliveryProblemsView />
    </div>
  );
}

export function ReviewsScreen() {
  const { me } = useSession();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["/api/v1/admin/reviews"], queryFn: async ({ signal }) => (await adminApi.reviewsList({}, { signal })).data });
  const toggle = useMutation({
    mutationFn: async (v: { id: string; status: "published" | "hidden" }) => (await adminApi.reviewsPartialUpdate(v.id, { status: v.status })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["/api/v1/admin/reviews"] }),
  });
  return (
    <div className="grid gap-6">
      <OrdersNav />
      <PageHeader title="Reviews" description="Reviews come only from customers whose order was delivered. Hide any that break your guidelines." />
      {list.data && list.data.results.length === 0 ? <EmptyState>No reviews yet.</EmptyState> : null}
      <ul className="grid gap-3">
        {(list.data?.results ?? []).map((r) => (
          <li key={r.id} className="grid gap-1 rounded-md border border-border p-3 text-sm">
            <p><strong>{r.product_name}</strong> · {"★".repeat(r.rating)}{"☆".repeat(5 - r.rating)} · {r.author_name} <Badge tone={r.status === "published" ? "success" : "neutral"}>{r.status}</Badge></p>
            {r.title ? <p className="font-medium">{r.title}</p> : null}
            {r.body ? <p className="whitespace-pre-line">{r.body}</p> : null}
            {can(me.permissions, "orders.review.edit") ? (
              <div><Button size="sm" variant="outline" onClick={() => toggle.mutate({ id: r.id, status: r.status === "published" ? "hidden" : "published" })}>{r.status === "published" ? "Hide" : "Publish"}</Button></div>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function SettlementsScreen() {
  const { me } = useSession();
  return (
    <div className="grid gap-6">
      <OrdersNav />
      <PageHeader title="Settlements" description="What Razorpay paid into your bank: each settlement with its fees, payments not settled yet, and anything that does not match an order here." />
      <SettlementsView canManage={me.permissions.includes("payments.settings.manage_settings")} />
    </div>
  );
}

export function SettingsScreen() {
  const pay = useQuery({ queryKey: ["/api/v1/admin/settings/payments"], queryFn: async ({ signal }) => (await adminApi.settingsPaymentsRetrieve({ signal })).data });
  const ship = useQuery({ queryKey: ["/api/v1/admin/settings/checkout"], queryFn: async ({ signal }) => (await adminApi.settingsCheckoutRetrieve({ signal })).data });
  // Kept here: the form remounts with the saved values, which would drop its own success state.
  const [paySaved, setPaySaved] = useState(false);
  return (
    <div className="grid gap-6">
      <OrdersNav />
      <PageHeader title="Payments & shipping" description="How customers pay, and what shipping costs." />
      {pay.data ? <PaymentForm key={JSON.stringify(pay.data)} initial={pay.data} saved={paySaved} onSaved={setPaySaved} /> : null}
      {pay.data ? <GoLiveChecklist settings={pay.data} /> : null}
      {ship.data ? <ShippingForm key={JSON.stringify(ship.data)} initial={ship.data} /> : null}
    </div>
  );
}

function PaymentForm({ initial, saved, onSaved }: { initial: adminApi.PaymentSettings; saved: boolean; onSaved: (saved: boolean) => void }) {
  const qc = useQueryClient();
  const [v, setV] = useState({ razorpay_enabled: initial.razorpay_enabled, razorpay_key_id: initial.razorpay_key_id, cod_enabled: initial.cod_enabled, cod_max_amount: initial.cod_max_amount ?? "" });
  const [secret, setSecret] = useState("");
  const [webhook, setWebhook] = useState("");
  const save = useMutation({
    mutationFn: async () => (await adminApi.settingsPaymentsPartialUpdate({
      ...v, cod_max_amount: v.cod_max_amount === "" ? null : String(v.cod_max_amount),
      ...(secret ? { razorpay_key_secret: secret } : {}), ...(webhook ? { razorpay_webhook_secret: webhook } : {}),
    })).data,
    onMutate: () => onSaved(false),
    onSuccess: (d) => { setSecret(""); setWebhook(""); onSaved(true); qc.setQueryData(["/api/v1/admin/settings/payments"], d); },
  });
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Payments</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          {save.error ? <Alert variant="destructive">{errText(save.error)}</Alert> : null}
          {saved && !save.error ? <Alert variant="success">Payment settings saved.</Alert> : null}
          {initial.simulator ? <Alert>Development mode: online payments use the built-in simulator unless Razorpay keys are set and enabled.</Alert> : null}
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={v.razorpay_enabled} onChange={(e) => setV((s) => ({ ...s, razorpay_enabled: e.target.checked }))} /> Accept online payments with Razorpay</label>
          <div className="grid gap-4 md:grid-cols-3">
            <FormField label="Razorpay key id" name="rzp-key" value={v.razorpay_key_id} placeholder="rzp_live_…" onChange={(e) => setV((s) => ({ ...s, razorpay_key_id: e.target.value }))} />
            <FormField label="Key secret" name="rzp-secret" type="password" autoComplete="off" value={secret} hint={initial.razorpay_key_secret_set ? "Saved. Leave empty to keep it." : "Not set"} onChange={(e) => setSecret(e.target.value)} />
            <FormField label="Webhook secret" name="rzp-webhook" type="password" autoComplete="off" value={webhook} hint={initial.razorpay_webhook_secret_set ? "Saved. Leave empty to keep it." : "Not set"} onChange={(e) => setWebhook(e.target.value)} />
          </div>
          <p className="text-xs text-muted-foreground">Secrets are encrypted and never shown again. Webhook URL: https://&lt;your store domain&gt;/api/v1/store/payments/razorpay/webhook</p>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={v.cod_enabled} onChange={(e) => setV((s) => ({ ...s, cod_enabled: e.target.checked }))} /> Offer cash on delivery</label>
          <FormField label="Cash on delivery up to (optional)" name="cod-max" inputMode="decimal" value={String(v.cod_max_amount ?? "")} onChange={(e) => setV((s) => ({ ...s, cod_max_amount: e.target.value }))} />
          <div><Button type="submit" disabled={save.isPending}>Save payment settings</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}

function ShippingForm({ initial }: { initial: adminApi.CheckoutSettings }) {
  const [v, setV] = useState({
    shipping_fee: String(initial.shipping_fee),
    free_shipping_threshold: initial.free_shipping_threshold ?? "",
    return_window_days: initial.return_window_days,
    allow_guest_checkout: initial.allow_guest_checkout,
    guest_cod_limit: String(initial.guest_cod_limit),
    payment_link_hours: initial.payment_link_hours,
    balance_due: initial.balance_due,
    allow_exchanges: initial.allow_exchanges,
  });
  const save = useMutation({ mutationFn: async () => (await adminApi.settingsCheckoutPartialUpdate({ ...v, free_shipping_threshold: v.free_shipping_threshold === "" ? null : String(v.free_shipping_threshold) })).data });
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Shipping and returns</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-4 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          {save.error ? <Alert variant="destructive" className="md:col-span-3">{errText(save.error)}</Alert> : null}
          {save.isSuccess ? <Alert variant="success" className="md:col-span-3">Shipping settings saved.</Alert> : null}
          <FormField label="Shipping fee" name="ship-fee" inputMode="decimal" value={v.shipping_fee} onChange={(e) => setV((s) => ({ ...s, shipping_fee: e.target.value }))} />
          <FormField label="Free shipping from (optional)" name="ship-free" inputMode="decimal" value={String(v.free_shipping_threshold)} onChange={(e) => setV((s) => ({ ...s, free_shipping_threshold: e.target.value }))} />
          <FormField label="Return window (days)" name="return-days" type="number" min={0} max={90} value={v.return_window_days} onChange={(e) => setV((s) => ({ ...s, return_window_days: Number(e.target.value) }))} />
          <FormField label="Payment link hold (hours)" name="payment-link-hours" type="number" min={1} max={720} value={v.payment_link_hours}
            hint="Orders you create with a payment link keep their items this long before they are cancelled unpaid."
            onChange={(e) => setV((s) => ({ ...s, payment_link_hours: Number(e.target.value) }))} />
          <label className="grid gap-2 text-sm">
            <span className="font-medium">Balance of deposit orders</span>
            <Select aria-label="Balance of deposit orders" value={v.balance_due} onChange={(e) => setV((s) => ({ ...s, balance_due: e.target.value as typeof s.balance_due }))}>
              <option value="before_dispatch">Paid before dispatch</option>
              <option value="on_delivery">Collected on delivery</option>
            </Select>
            <span className="text-muted-foreground">For made-to-order items with a deposit.</span>
          </label>
          <label className="flex items-center gap-2 text-sm md:col-span-3">
            <input type="checkbox" checked={v.allow_exchanges} onChange={(e) => setV((s) => ({ ...s, allow_exchanges: e.target.checked }))} />
            Customers can ask for an exchange (another size or colour) instead of a refund
          </label>
          <fieldset className="grid gap-3 md:col-span-3">
            <legend className="mb-1 text-sm font-medium">Guest checkout</legend>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={v.allow_guest_checkout} onChange={(e) => setV((s) => ({ ...s, allow_guest_checkout: e.target.checked }))} />
              Let shoppers order without an account
            </label>
            <div className="grid gap-4 md:grid-cols-3">
              <FormField
                label="Cash on delivery for guests, up to"
                name="guest-cod-limit"
                inputMode="decimal"
                value={v.guest_cod_limit}
                hint="0 means guests pay online. Limits fake cash-on-delivery orders."
                onChange={(e) => setV((s) => ({ ...s, guest_cod_limit: e.target.value }))}
              />
            </div>
            <p className="text-xs text-muted-foreground">
              Guests get a private link to their order by email. Codes for specific customers or first orders still need an account.
            </p>
          </fieldset>
          <div><Button type="submit" disabled={save.isPending}>Save shipping settings</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}
