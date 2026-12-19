"use client";

import * as storeApi from "@platform/api-client/store";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { useCustomer } from "@/features/auth/hooks";
import { useStore } from "@/features/store/store-context";

import { ORDERS_KEY, STATUS_LABEL, apiErrorText, formatMoney, useCheckoutOptions, useOrder, useOrders } from "./hooks";
import { paySimulated, payWithRazorpay } from "./payment";

const date = (v: string) => new Date(v).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });

export function OrdersView() {
  const store = useStore();
  const { customer, isLoading, signedOut } = useCustomer();
  const orders = useOrders();
  if (isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (signedOut || !customer) return <p><Link className="underline" href="/login?next=/account/orders">Sign in</Link> to see your orders.</p>;
  const rows = orders.data?.results ?? [];
  return (
    <div className="grid gap-6">
      <h1 className="text-3xl font-bold tracking-tight">Orders</h1>
      {orders.isSuccess && rows.length === 0 ? <p className="text-muted-foreground">No orders yet. <Link className="underline" href="/search">Start shopping</Link></p> : null}
      <ul aria-label="Orders" className="grid gap-3">
        {rows.map((o) => (
          <li key={o.id}>
            <Link href={`/account/orders/${o.number}`} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border p-4 text-sm hover:bg-muted/40">
              <span className="font-medium">{o.number}</span>
              <span>{date(o.created_at)}</span>
              <span>{o.item_count} item{o.item_count === 1 ? "" : "s"}</span>
              <span className="rounded-full bg-muted px-2 py-0.5">{STATUS_LABEL[o.status] ?? o.status}</span>
              <span className="font-medium">{formatMoney(o.total, store.tenant.currency)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

const REASONS = [
  ["damaged", "Arrived damaged"], ["wrong_item", "Wrong item"], ["not_as_described", "Not as described"],
  ["size_fit", "Size or fit"], ["changed_mind", "Changed my mind"], ["other", "Other"],
] as const;

/**
 * One order. With ``guestKey`` (from a guest's private order link) the order is opened through the
 * guest endpoints: the shopper can follow it, pay for it and get the invoice and downloads.
 * Cancelling, returns and seller ratings need an account.
 */
export function OrderView({ number, guestKey }: { number: string; guestKey?: string }) {
  const store = useStore();
  const currency = store.tenant.currency;
  const params = useSearchParams();
  const qc = useQueryClient();
  const { customer } = useCustomer();
  const order = useOrder(number, guestKey);
  const [returning, setReturning] = useState(false);
  const guest = guestKey !== undefined;
  const keyParam = guest ? `?key=${encodeURIComponent(guestKey)}` : "";
  const base = guest ? `/api/v1/store/guest-orders/${number}` : `/api/v1/store/account/orders/${number}`;
  const refresh = (o: storeApi.OrderDetail) => {
    if (guest) {
      qc.setQueryData(["guest-order", number, guestKey], o);
      return;
    }
    qc.setQueryData([...ORDERS_KEY, number], o);
    void qc.invalidateQueries({ queryKey: ORDERS_KEY });
  };
  const cancel = useMutation({ mutationFn: async () => (await storeApi.accountOrdersCancelCreate(number, { reason: "Cancelled by the customer" })).data, onSuccess: refresh });
  const pay = useMutation({
    mutationFn: async () => {
      const p = guest
        ? (await storeApi.guestOrdersPayCreate(number, { key: guestKey })).data
        : (await storeApi.accountOrdersPayCreate(number)).data;
      const email = customer?.email ?? order.data?.email;
      return p.simulated ? paySimulated(number, guestKey) : payWithRazorpay(number, p, { storeName: store.branding.store_name, email }, guestKey);
    },
    onSuccess: refresh,
  });
  if (order.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (order.isError || !order.data) {
    return guest
      ? <p>Order not found. Open the link from your order email again, or <Link className="underline" href="/login">sign in</Link>.</p>
      : <p>Order not found. <Link className="underline" href="/account/orders">Your orders</Link></p>;
  }
  const o = order.data;
  const a = o.shipping_address as Record<string, string>;
  return (
    <div className="grid gap-6">
      <div>
        {guest ? null : <Link href="/account/orders" className="text-sm text-muted-foreground underline">← Orders</Link>}
        <h1 className="mt-2 text-3xl font-bold tracking-tight">Order {o.number}</h1>
        <p className="text-sm text-muted-foreground">Placed {date(o.created_at)}</p>
        {o.exchange_for ? (
          <p className="text-sm">
            Exchange for items you returned from order{" "}
            {guest ? o.exchange_for : <Link className="underline" href={`/account/orders/${o.exchange_for}`}>{o.exchange_for}</Link>}.
          </p>
        ) : null}
      </div>
      {params.get("placed") && o.status !== "pending_payment" ? <p role="status" className="rounded-md bg-green-50 p-3 text-green-800">Thank you! Your order is confirmed.</p> : null}
      {guest ? (
        <div className="grid gap-1 rounded-md border border-border p-3 text-sm">
          <p>We emailed a link to this page to <strong>{o.email}</strong>. Keep it: it is the only way to open this order without an account, and anyone with it can see the order.</p>
          {customer ? null : (
            <p><Link className="underline" href={`/register?email=${encodeURIComponent(o.email)}`}>Create an account</Link> with this email to see all your orders in one place. They appear once you verify your email.</p>
          )}
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <span className="rounded-full bg-muted px-3 py-1 text-sm font-medium" data-testid="order-status">{STATUS_LABEL[o.status] ?? o.status}</span>
        <span className="text-sm">Payment: {o.payment_status_label}</span>
        {o.amount_to_pay ? (
          <button type="button" className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground" disabled={pay.isPending} onClick={() => pay.mutate()}>
            {o.status === "pending_payment" ? `Pay ${formatMoney(o.amount_to_pay, currency)} now` : `Pay the balance of ${formatMoney(o.amount_to_pay, currency)}`}
          </button>
        ) : null}
        {o.can_cancel && !guest ? (
          <button type="button" className="rounded-md border border-border px-4 py-2 text-sm" disabled={cancel.isPending}
            onClick={() => { if (window.confirm("Cancel this order?")) cancel.mutate(); }}>Cancel order</button>
        ) : null}
        {o.can_return && !guest && !returning ? <button type="button" className="rounded-md border border-border px-4 py-2 text-sm" onClick={() => setReturning(true)}>Return items</button> : null}
        {o.status !== "pending_payment" ? <a className="text-sm underline" href={`${base}/invoice${keyParam}`}>Invoice (PDF)</a> : null}
      </div>
      {pay.error || cancel.error ? <p role="alert" className="text-sm text-red-700">{apiErrorText(pay.error ?? cancel.error)}</p> : null}
      {returning ? <ReturnForm order={o} onDone={(d) => { setReturning(false); if (d) refresh(d); }} /> : null}
      {o.returns.length ? (
        <section className="grid gap-2">
          <h2 className="text-lg font-semibold">Returns</h2>
          <ul className="grid gap-2 text-sm" aria-label="Returns">
            {o.returns.map((r) => (
              <li key={r.id} className="grid gap-1 rounded-md border border-border p-3">
                <span className="font-medium">{r.number} · {RETURN_STATUS[r.status] ?? r.status}</span>
                <span>{r.lines.map((l) => `${l.quantity} × ${l.product_name}`).join(", ")}</span>
                {r.resolution === "exchange" ? (
                  <span>
                    Exchange for {r.exchange_items.map((i) => `${i.quantity} × ${i.product}${i.label ? ` (${i.label})` : ""}`).join(", ")}
                    {r.replacement_order ? (
                      <> · replacement order {guest ? r.replacement_order : <Link className="underline" href={`/account/orders/${r.replacement_order}`}>{r.replacement_order}</Link>}</>
                    ) : null}
                  </span>
                ) : null}
                {r.refund_amount ? <span>Refunded {formatMoney(r.refund_amount, currency)}</span> : null}
                {r.staff_note ? <span className="text-muted-foreground">{r.staff_note}</span> : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      <section className="grid gap-2">
        <h2 className="text-lg font-semibold">Items</h2>
        <ul className="grid gap-2 text-sm" aria-label="Order items">
          {o.lines.map((ln) => (
            <li key={ln.id} className="flex justify-between gap-3 rounded-md border border-border p-3">
              <span>
                {ln.quantity} × {ln.product_slug ? <Link className="underline" href={`/p/${ln.product_slug}`}>{ln.product_name}</Link> : ln.product_name}
                {ln.variant_label ? ` (${ln.variant_label})` : ""}
                {ln.customization.map((c) => <span key={c.label} className="block text-xs">{c.label}: {c.value}</span>)}
                {ln.returned_quantity ? <span className="block text-xs">Returned: {ln.returned_quantity}</span> : null}
                {ln.cancelled_quantity ? <span className="block text-xs">Cancelled: {ln.cancelled_quantity}</span> : null}
              </span>
              <span>{formatMoney(ln.line_total, currency)}</span>
            </li>
          ))}
        </ul>
        <div className="ml-auto grid w-64 gap-1 text-sm">
          <div className="flex justify-between"><span>Subtotal</span><span>{formatMoney(o.subtotal, currency)}</span></div>
          {Number(o.discount_total) - Number(o.points_discount ?? 0) > 0 ? <div className="flex justify-between text-green-700"><span>Discount{o.coupon_code ? ` (${o.coupon_code})` : ""}</span><span>−{formatMoney(Number(o.discount_total) - Number(o.points_discount ?? 0), currency)}</span></div> : null}
          {Number(o.points_discount ?? 0) ? <div className="flex justify-between text-green-700"><span>Points ({o.points_redeemed})</span><span>−{formatMoney(o.points_discount, currency)}</span></div> : null}
          <div className="flex justify-between"><span>Shipping</span><span>{Number(o.shipping_total) ? formatMoney(o.shipping_total, currency) : "Free"}</span></div>
          <div className="flex justify-between font-semibold"><span>Total</span><span>{formatMoney(o.total, currency)}</span></div>
          {(o.gift_cards ?? []).map((g, i) => (
            <div key={i} className="flex justify-between text-muted-foreground" data-testid="order-gift-card">
              <span>Paid by gift card <span className="font-mono">•••• {g.last4}</span>{Number(g.refunded) ? ` (${formatMoney(g.refunded, currency)} put back)` : ""}</span>
              <span>{formatMoney(g.amount, currency)}</span>
            </div>
          ))}
          {o.seller_gstin ? <div className="flex justify-between text-muted-foreground"><span>Includes GST</span><span>{formatMoney(o.tax_total, currency)}</span></div> : null}
          {o.installments.map((i) => (
            <div key={i.id} className="flex justify-between text-muted-foreground">
              <span>{i.kind === "deposit" ? "Deposit" : "Balance"} ({i.status === "paid" ? "paid" : i.status === "due" ? "due" : "cancelled"})</span>
              <span>{formatMoney(i.amount, currency)}</span>
            </div>
          ))}
          {Number(o.cancelled_total) ? <div className="flex justify-between"><span>Cancelled items</span><span>−{formatMoney(o.cancelled_total, currency)}</span></div> : null}
          {Number(o.refunded_total) ? <div className="flex justify-between text-green-700"><span>Refunded</span><span>{formatMoney(o.refunded_total, currency)}</span></div> : null}
        </div>
      </section>
      {o.seller_orders.length && !guest ? <SellerOrders order={o} onDone={() => void qc.invalidateQueries({ queryKey: ORDERS_KEY })} /> : null}
      {o.downloads.length ? (
        <section className="grid gap-2">
          <h2 className="text-lg font-semibold">Downloads</h2>
          {o.downloads.map((d) => <a key={d.id} className="text-sm underline" href={`${base}/downloads/${d.id}${keyParam}`}>{d.name}</a>)}
        </section>
      ) : null}
      {o.shipments.length ? (
        <section className="grid gap-2">
          <h2 className="text-lg font-semibold">Shipments</h2>
          {o.shipments.map((s) => (
            <div key={s.id} className="grid gap-1 text-sm">
              <p>
                <strong>{s.number}</strong> · {s.status_label}{s.carrier ? ` · ${s.carrier}` : ""}
                {s.tracking_number ? ` · ${s.tracking_number}` : ""}
                {s.tracking_url ? <> · <a className="underline" href={s.tracking_url} target="_blank" rel="noopener noreferrer">Track</a></> : null}
              </p>
              {s.tracking.length ? (
                <ol aria-label={`Courier updates for ${s.number}`} className="grid gap-1 border-l border-border pl-3 text-xs">
                  {s.tracking.map((t, i) => (
                    <li key={i}>{t.at ? <span className="text-muted-foreground">{date(t.at)} · </span> : null}{t.text}{t.location ? ` (${t.location})` : ""}</li>
                  ))}
                </ol>
              ) : null}
            </div>
          ))}
        </section>
      ) : null}
      <section className="grid gap-2">
        <h2 className="text-lg font-semibold">Tracking</h2>
        <ol aria-label="Order timeline" className="grid gap-2 border-l border-border pl-4 text-sm">
          {o.events.map((e, i) => (
            <li key={i}><span className="text-muted-foreground">{date(e.created_at)}</span> · {e.message}</li>
          ))}
        </ol>
      </section>
      <section className="grid gap-1 text-sm">
        <h2 className="text-lg font-semibold">Delivery address</h2>
        <p>{a.full_name}<br />{a.line1}{a.line2 ? `, ${a.line2}` : ""}<br />{a.city}, {a.state} {a.postal_code}<br />{a.phone}</p>
      </section>
    </div>
  );
}

const RETURN_STATUS: Record<string, string> = {
  requested: "Requested",
  approved: "Approved: send the items back",
  rejected: "Not accepted",
  received: "Items received",
  refunded: "Refunded",
  exchanged: "Exchanged",
  cancelled: "Cancelled",
};

function ReturnForm({ order, onDone }: { order: storeApi.OrderDetail; onDone: (o: storeApi.OrderDetail | null) => void }) {
  const returnable = (l: storeApi.OrderDetail["lines"][number]) => l.quantity - l.cancelled_quantity - l.returned_quantity;
  const shippable = order.lines.filter((l) => l.requires_shipping && returnable(l) > 0);
  const [qty, setQty] = useState<Record<string, number>>({});
  const [reason, setReason] = useState("damaged");
  const [note, setNote] = useState("");
  const exchangesOk = Boolean(useCheckoutOptions().data?.exchanges_available);
  const [resolution, setResolution] = useState<"refund" | "exchange">("refund");
  const [swap, setSwap] = useState("");
  const options = useQuery({
    queryKey: ["exchange-options", order.number],
    queryFn: async ({ signal }) => (await storeApi.accountOrdersExchangeOptionsList(order.number, { signal })).data,
    enabled: exchangesOk && resolution === "exchange",
  });
  const submit = useMutation({
    mutationFn: async () => (await storeApi.accountOrdersReturnsCreate(order.number, {
      reason: reason as storeApi.ReturnRequestWriteRequest["reason"], note,
      lines: Object.fromEntries(Object.entries(qty).filter(([, q]) => q > 0)),
      ...(resolution === "exchange" ? { resolution, exchange_items: [{ variant: swap, quantity: Math.max(1, Object.values(qty).reduce((a, b) => a + b, 0)) }] } : {}),
    })).data,
    onSuccess: (o) => onDone(o),
  });
  return (
    <form className="grid gap-3 rounded-lg border border-border p-4 text-sm" onSubmit={(e) => { e.preventDefault(); submit.mutate(); }}>
      <h2 className="text-lg font-semibold">Return items</h2>
      {shippable.map((l) => (
        <label key={l.id} className="flex items-center justify-between gap-3">
          <span>{l.product_name}{l.variant_label ? ` (${l.variant_label})` : ""}</span>
          <select aria-label={`Return quantity of ${l.product_name}`} value={qty[l.id] ?? 0} onChange={(e) => setQty((s) => ({ ...s, [l.id]: Number(e.target.value) }))} className="rounded-md border border-border px-2 py-1">
            {Array.from({ length: returnable(l) + 1 }, (_, i) => <option key={i} value={i}>{i}</option>)}
          </select>
        </label>
      ))}
      <label className="grid gap-1">
        <span>Reason</span>
        <select value={reason} onChange={(e) => setReason(e.target.value)} className="rounded-md border border-border px-2 py-2">
          {REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </label>
      {exchangesOk ? (
        <fieldset className="grid gap-2">
          <legend className="mb-1">What would you like?</legend>
          <label className="flex items-center gap-2"><input type="radio" name="resolution" checked={resolution === "refund"} onChange={() => setResolution("refund")} /> A refund</label>
          <label className="flex items-center gap-2"><input type="radio" name="resolution" checked={resolution === "exchange"} onChange={() => setResolution("exchange")} /> An exchange (another size or colour)</label>
          {resolution === "exchange" ? (
            <label className="grid gap-1">
              <span>Send me instead</span>
              <select aria-label="Exchange for" required value={swap} onChange={(e) => setSwap(e.target.value)} className="rounded-md border border-border px-2 py-2">
                <option value="">Choose…</option>
                {(options.data ?? []).map((x) => (
                  <option key={String(x.variant)} value={String(x.variant)} disabled={x.available === 0}>
                    {x.product}{x.label ? ` (${x.label})` : ""} · {formatMoney(x.price, order.currency)}{x.available === 0 ? " · sold out" : ""}
                  </option>
                ))}
              </select>
              <span className="text-xs text-muted-foreground">Your returned items pay for it. If it costs more you pay the difference before we send it; if less, we refund the rest once your items arrive.</span>
            </label>
          ) : null}
        </fieldset>
      ) : null}
      <label className="grid gap-1"><span>Details (optional)</span><textarea maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} className="rounded-md border border-border px-3 py-2" /></label>
      {submit.error ? <p role="alert" className="text-red-700">{apiErrorText(submit.error)}</p> : null}
      <div className="flex gap-3">
        <button type="submit" disabled={submit.isPending || (resolution === "exchange" && !swap)} className="rounded-md bg-primary px-4 py-2 font-medium text-primary-foreground">{resolution === "exchange" ? "Request exchange" : "Request return"}</button>
        <button type="button" className="underline" onClick={() => onDone(null)}>Cancel</button>
      </div>
    </form>
  );
}

type OrderDetail = NonNullable<ReturnType<typeof useOrder>["data"]>;

/** Marketplace orders: which seller ships what, and a one-time seller rating after delivery. */
function SellerOrders({ order, onDone }: { order: OrderDetail; onDone: () => void }) {
  const [rating, setRating] = useState<Record<string, number>>({});
  const [body, setBody] = useState<Record<string, string>>({});
  const review = useMutation({
    mutationFn: async (id: string) => storeApi.accountSellerReviewsCreate({ seller_order: id, rating: rating[id] ?? 5, body: body[id] ?? "" }),
    onSuccess: onDone,
  });
  return (
    <section className="grid gap-2" aria-labelledby="sellers-h">
      <h2 id="sellers-h" className="text-lg font-semibold">Sellers</h2>
      {review.isSuccess ? <p role="status" className="text-sm text-green-700">Thanks for rating the seller.</p> : null}
      {review.error ? <p role="alert" className="text-sm text-red-700">{apiErrorText(review.error)}</p> : null}
      <ul className="grid gap-2 text-sm">
        {order.seller_orders.map((so) => (
          <li key={so.id} className="grid gap-2 rounded-md border border-border p-3">
            <span>
              <Link className="underline" href={`/s/${so.seller_slug}`}>{so.seller_name}</Link>
              <span className="text-muted-foreground"> · {so.number} · {so.status.replace(/_/g, " ")}</span>
            </span>
            {so.can_review ? (
              <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); review.mutate(so.id); }}>
                <label className="grid gap-1 text-xs">Rating
                  <select className="h-9 rounded-md border border-border px-2 text-sm" value={rating[so.id] ?? 5} onChange={(e) => setRating({ ...rating, [so.id]: Number(e.target.value) })}>
                    {[5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n} ★</option>)}
                  </select>
                </label>
                <label className="grid flex-1 gap-1 text-xs">Comment (optional)
                  <input className="h-9 rounded-md border border-border px-2 text-sm" maxLength={1000} value={body[so.id] ?? ""} onChange={(e) => setBody({ ...body, [so.id]: e.target.value })} />
                </label>
                <button type="submit" className="h-9 rounded-md border border-border px-3" disabled={review.isPending}>Rate seller</button>
              </form>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
