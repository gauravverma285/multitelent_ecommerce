"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Button, Card, CardContent, CardHeader, CardTitle, FormField, Input, PageHeader, Select, Table, TD, TH, THead, Textarea } from "@platform/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { OrdersNav } from "./orders-screens";

type Line = { variant: string; quantity: number; product: string; label: string; sku: string; price: string; available: number | null };
type Address = { full_name: string; phone: string; line1: string; line2: string; city: string; state: string; postal_code: string };
type Method = adminApi.ManualOrderPaymentMethodEnum;

const EMPTY_ADDRESS: Address = { full_name: "", phone: "", line1: "", line2: "", city: "", state: "", postal_code: "" };

const money = (v: string | number | null | undefined, currency = "INR") =>
  v === null || v === undefined ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency }).format(Number(v));

/** Field errors from the API, keyed like "address.city" or "lines[0].quantity". */
function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

function errText(err: unknown): string | null {
  if (!err) return null;
  return err instanceof Error ? err.message : "Something went wrong.";
}

/** Debounce a value (search box, live price quote). */
function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function NewOrderScreen() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const [q, setQ] = useState("");
  const [address, setAddress] = useState<Address>(EMPTY_ADDRESS);
  const [coupon, setCoupon] = useState("");
  const [method, setMethod] = useState<Method>("cod");
  const [offlineMethod, setOfflineMethod] = useState("");
  const [offlineRef, setOfflineRef] = useState("");
  const [note, setNote] = useState("");

  const search = useDebounced(q.trim());
  const items = useQuery({
    queryKey: ["manual-items", search],
    enabled: search.length > 0,
    queryFn: async ({ signal }) => (await adminApi.ordersManualItemsList({ q: search }, { signal })).data,
  });

  const quoteBody = useDebounced({
    lines: lines.map((l) => ({ variant: l.variant, quantity: l.quantity })),
    coupon_code: coupon.trim() || undefined,
    address: address.postal_code ? address : undefined,
  }, 400);
  const quote = useQuery({
    queryKey: ["manual-quote", quoteBody],
    enabled: quoteBody.lines.length > 0,
    queryFn: async () => (await adminApi.ordersManualQuoteCreate(quoteBody)).data,
    placeholderData: (p) => p,
  });

  const create = useMutation({
    mutationFn: async () => (await adminApi.ordersManualCreate({
      email: email.trim(),
      lines: lines.map((l) => ({ variant: l.variant, quantity: l.quantity })),
      address,
      coupon_code: coupon.trim() || undefined,
      payment_method: method,
      offline_method: method === "offline" ? offlineMethod : undefined,
      offline_reference: method === "offline" ? offlineRef : undefined,
      note: note || undefined,
    })).data,
    onSuccess: (order) => router.push(`/orders/${order.id}`),
  });
  const errors = fieldErrors(create.error);

  const addItem = (it: adminApi.ManualItem) => {
    setLines((ls) => {
      const found = ls.find((l) => l.variant === it.variant);
      if (found) return ls.map((l) => (l.variant === it.variant ? { ...l, quantity: l.quantity + 1 } : l));
      return [...ls, { variant: it.variant, quantity: 1, product: it.product, label: it.label, sku: it.sku, price: it.price, available: it.available }];
    });
    setQ("");
  };
  const setAddr = (k: keyof Address) => (e: React.ChangeEvent<HTMLInputElement>) => setAddress((a) => ({ ...a, [k]: e.target.value }));
  const priced = quote.data;
  const problems = new Set((priced?.problems ?? []).map((p) => priced?.lines.find((l) => l.id === p.line)?.sku));

  return (
    <div className="grid gap-6">
      <OrdersNav />
      <PageHeader title="New order" description="Take an order by phone or email. Prices, discounts, GST and shipping work exactly as at checkout." />
      <form className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader><CardTitle className="text-base">Customer</CardTitle></CardHeader>
            <CardContent className="grid gap-2">
              <FormField label="Customer email" name="email" type="email" required value={email} error={errors.email}
                hint="If they have an account in your store, the order goes there. Otherwise they get a private link to it by email."
                onChange={(e) => setEmail(e.target.value)} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-base">Items</CardTitle></CardHeader>
            <CardContent className="grid gap-3">
              <div className="relative">
                <Input aria-label="Find a product" placeholder="Search by name, SKU or barcode" value={q} onChange={(e) => setQ(e.target.value)} />
                {search && items.data ? (
                  <ul aria-label="Matching products" className="absolute z-10 mt-1 max-h-72 w-full overflow-auto rounded-md border border-border bg-background shadow-lg">
                    {items.data.length === 0 ? <li className="px-3 py-2 text-sm text-muted-foreground">No products found.</li> : null}
                    {items.data.map((it) => (
                      <li key={it.variant}>
                        <button type="button" className="flex w-full justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-muted" onClick={() => addItem(it)}>
                          <span>{it.product}{it.label ? ` (${it.label})` : ""}<span className="block text-xs text-muted-foreground">{it.sku}{it.available !== null ? ` · ${it.available} available` : ""}</span></span>
                          <span>{money(it.price)}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
              {errors.lines ? <Alert variant="destructive">{errors.lines}</Alert> : null}
              {lines.length ? (
                <Table aria-label="Order items">
                  <THead><tr><TH>Item</TH><TH className="w-28 text-right">Qty</TH><TH className="text-right">Price</TH><TH><span className="sr-only">Remove</span></TH></tr></THead>
                  <tbody>
                    {lines.map((l, i) => (
                      <tr key={l.variant}>
                        <TD>{l.product}{l.label ? ` (${l.label})` : ""}<span className="block text-xs text-muted-foreground">{l.sku}{l.available !== null ? ` · ${l.available} available` : ""}</span>
                          {problems.has(l.sku) ? <span className="block text-xs text-destructive">Not available to order</span> : null}
                          {errors[`lines[${i}]`] ? <span className="block text-xs text-destructive">{errors[`lines[${i}]`]}</span> : null}</TD>
                        <TD className="text-right">
                          <Input type="number" min={1} max={999} className="ml-auto w-20" aria-label={`Quantity of ${l.sku}`} value={l.quantity}
                            onChange={(e) => { const n = Math.max(1, Number(e.target.value) || 1); setLines((ls) => ls.map((x) => (x.variant === l.variant ? { ...x, quantity: n } : x))); }} />
                        </TD>
                        <TD className="text-right">{money(Number(l.price) * l.quantity)}</TD>
                        <TD className="text-right"><Button type="button" size="sm" variant="ghost" aria-label={`Remove ${l.sku}`} onClick={() => setLines((ls) => ls.filter((x) => x.variant !== l.variant))}>Remove</Button></TD>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              ) : <p className="text-sm text-muted-foreground">Search above and pick products to add them.</p>}
              <FormField label="Discount code (optional)" name="coupon" value={coupon} onChange={(e) => setCoupon(e.target.value)}
                hint={priced?.coupon_problem ? priced.coupon_problem : priced?.coupon ? `Applied: ${priced.coupon.name}` : undefined} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-base">Delivery address</CardTitle></CardHeader>
            <CardContent className="grid gap-3 md:grid-cols-2">
              <FormField label="Full name" name="full_name" required value={address.full_name} error={errors["address.full_name"]} onChange={setAddr("full_name")} />
              <FormField label="Phone" name="phone" type="tel" required value={address.phone} error={errors["address.phone"]} onChange={setAddr("phone")} />
              <div className="md:col-span-2"><FormField label="Address line 1" name="line1" required value={address.line1} error={errors["address.line1"]} onChange={setAddr("line1")} /></div>
              <div className="md:col-span-2"><FormField label="Address line 2 (optional)" name="line2" value={address.line2} onChange={setAddr("line2")} /></div>
              <FormField label="City" name="city" required value={address.city} error={errors["address.city"]} onChange={setAddr("city")} />
              <FormField label="State" name="state" required value={address.state} error={errors["address.state"]} onChange={setAddr("state")} />
              <FormField label="PIN code" name="postal_code" required inputMode="numeric" value={address.postal_code} error={errors["address.postal_code"]} onChange={setAddr("postal_code")} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-base">Payment</CardTitle></CardHeader>
            <CardContent className="grid gap-3">
              <Select aria-label="Payment" value={method} onChange={(e) => setMethod(e.target.value as Method)}>
                <option value="cod">Cash on delivery</option>
                <option value="razorpay">Send a payment link (customer pays online)</option>
                <option value="offline">Already paid (bank transfer, UPI, cash…)</option>
              </Select>
              {method === "razorpay" ? <p className="text-sm text-muted-foreground">The customer gets an email with a link to pay. The items are held for them until then (Payments &amp; shipping → payment link hold).</p> : null}
              {method === "offline" ? (
                <div className="grid gap-3 md:grid-cols-2">
                  <FormField label="How they paid" name="offline_method" required placeholder="Bank transfer" value={offlineMethod} error={errors.offline_method} onChange={(e) => setOfflineMethod(e.target.value)} />
                  <FormField label="Reference (optional)" name="offline_reference" placeholder="UTR or receipt number" value={offlineRef} onChange={(e) => setOfflineRef(e.target.value)} />
                </div>
              ) : null}
              <label className="grid gap-1 text-sm">
                <span className="font-medium">Note for the order (optional)</span>
                <Textarea aria-label="Note" value={note} onChange={(e) => setNote(e.target.value)} rows={2} />
              </label>
            </CardContent>
          </Card>
        </div>

        <Card className="h-fit lg:sticky lg:top-4">
          <CardHeader><CardTitle className="text-base">Summary</CardTitle></CardHeader>
          <CardContent className="grid gap-2 text-sm" aria-live="polite">
            <div className="flex justify-between"><span>Subtotal</span><span>{money(priced?.subtotal ?? 0)}</span></div>
            {Number(priced?.discount_total) ? <div className="flex justify-between text-green-700"><span>Discount</span><span>−{money(priced?.discount_total)}</span></div> : null}
            <div className="flex justify-between"><span>Shipping</span><span>{priced ? (Number(priced.shipping_total) ? money(priced.shipping_total) : "Free") : "—"}</span></div>
            <div className="flex justify-between font-semibold" data-testid="manual-total"><span>Total</span><span>{money(priced?.total ?? 0)}</span></div>
            <p className="text-xs text-muted-foreground">Shipping uses the delivery PIN code once entered. GST, if registered, is included in prices.</p>
            {create.error ? <Alert variant="destructive">{errText(create.error)}</Alert> : null}
            <Button type="submit" disabled={create.isPending || lines.length === 0}>{create.isPending ? "Creating…" : "Create order"}</Button>
            <Link href="/orders" className="text-center text-sm text-muted-foreground hover:underline">Cancel</Link>
          </CardContent>
        </Card>
      </form>
    </div>
  );
}
