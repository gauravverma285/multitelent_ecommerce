"use client";

import { ApiError } from "@platform/api-client/http";
import * as storeApi from "@platform/api-client/store";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useCustomer } from "@/features/auth/hooks";
import { useStore } from "@/features/store/store-context";

import { CART_KEY, ORDERS_KEY, apiErrorText, formatMoney, useCart, useCheckoutOptions } from "./hooks";
import { DiscountLines, GiftCardsBox, PointsChoice } from "./cart-view";
import { paySimulated, payWithRazorpay } from "./payment";

const EMPTY = { full_name: "", phone: "", line1: "", line2: "", city: "", state: "", postal_code: "", country: "IN" };

export function CheckoutView() {
  const store = useStore();
  const currency = store.tenant.currency;
  const router = useRouter();
  const qc = useQueryClient();
  const { customer, isLoading, signedOut } = useCustomer();
  const cart = useCart();
  const options = useCheckoutOptions();
  const addresses = useQuery({
    queryKey: ["/api/v1/store/account/addresses"],
    queryFn: async ({ signal }) => (await storeApi.accountAddressesList({ signal })).data,
    enabled: Boolean(customer),
  });
  const states = useQuery({
    queryKey: ["indian-states"],
    queryFn: async ({ signal }) => (await storeApi.geoIndianStatesRetrieve({ signal })).data.states,
    staleTime: Infinity,
  });
  const [addressId, setAddressId] = useState<string | null>(null);
  const [address, setAddress] = useState(EMPTY);
  const [save, setSave] = useState(true);
  const [method, setMethod] = useState<"cod" | "razorpay" | null>(null);
  const [note, setNote] = useState("");
  const [gstin, setGstin] = useState("");
  const [whatsapp, setWhatsapp] = useState(false);
  // Phase 14: consent to offers, asked with unticked boxes (never ticked for the shopper).
  const [offersEmail, setOffersEmail] = useState(false);
  const [offersWhatsapp, setOffersWhatsapp] = useState(false);
  const [email, setEmail] = useState("");
  const [payError, setPayError] = useState<string | null>(null);

  const guest = !customer && Boolean(options.data?.guest_checkout);
  const saved = addresses.data ?? [];
  const chosen = addressId ?? saved.find((a) => a.is_default_shipping)?.id ?? (saved[0]?.id || null);
  const useNew = chosen === null || addressId === "new";
  const opts = options.data;
  // Gift cards (Phase 14) pay first; when they cover everything there is nothing else to choose.
  const covered = Boolean(cart.data && Number(cart.data.gift_card_total ?? 0) > 0 && Number(cart.data.amount_due ?? 0) <= 0);
  const payMethod: "cod" | "razorpay" | "gift_card" = covered ? "gift_card" : method ?? (opts?.online_available ? "razorpay" : "cod");

  const place = useMutation({
    mutationFn: async () => {
      const common = {
        payment_method: payMethod,
        note,
        ...(gstin ? { buyer_gstin: gstin } : {}),
        ...(whatsapp && opts?.whatsapp_updates ? { whatsapp_opt_in: true } : {}),
        ...(offersEmail && opts?.marketing_email ? { marketing_email: true } : {}),
        ...(offersWhatsapp && opts?.marketing_whatsapp ? { marketing_whatsapp: true } : {}),
      };
      if (guest) {
        const res = (await storeApi.checkoutGuestCreate({ ...common, email, address })).data;
        return { order: res.order, payment: res.payment, guestKey: res.guest_key as string | undefined };
      }
      const body: storeApi.CheckoutRequest = {
        ...common,
        ...(useNew ? { address, save_address: save } : { address_id: chosen! }),
      };
      const res = (await storeApi.checkoutCreate(body)).data;
      return { order: res.order, payment: res.payment, guestKey: undefined };
    },
    onSuccess: async (res) => {
      const number = res.order.number;
      const page = res.guestKey ? `/order/${number}?key=${encodeURIComponent(res.guestKey)}&` : `/account/orders/${number}?`;
      void qc.invalidateQueries({ queryKey: ORDERS_KEY });
      if (res.payment) {
        try {
          if (res.payment.simulated) await paySimulated(number, res.guestKey);
          else await payWithRazorpay(number, res.payment, { storeName: store.branding.store_name, email: customer?.email ?? email, name: address.full_name, phone: address.phone }, res.guestKey);
        } catch (err) {
          setPayError(err instanceof Error ? err.message : "Payment was not completed.");
          router.push(`${page}payment=pending`);
          return;
        }
      }
      void qc.invalidateQueries({ queryKey: CART_KEY });
      router.push(`${page}placed=1`);
    },
  });

  if (isLoading || cart.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if ((signedOut || !customer) && options.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if ((signedOut || !customer) && !guest) return <p><Link className="underline" href="/login?next=/checkout">Sign in</Link> to check out.</p>;
  if (!cart.data || cart.data.lines.length === 0) return <p>Your cart is empty. <Link className="underline" href="/search">Browse products</Link></p>;

  const fieldErrors = place.error instanceof ApiError ? place.error.fields : {};
  const err = (k: string) => fieldErrors[`address.${k}`]?.join(" ");
  const input = (k: keyof typeof EMPTY, label: string, extra: Record<string, unknown> = {}) => (
    <label className="grid gap-1 text-sm">
      <span>{label}</span>
      <input className="rounded-md border border-border px-3 py-2" value={address[k]} aria-invalid={err(k) ? true : undefined}
        onChange={(e) => setAddress((s) => ({ ...s, [k]: e.target.value }))} {...extra} />
      {err(k) ? <span className="text-xs text-red-700">{err(k)}</span> : null}
    </label>
  );
  const c = cart.data;
  // Phase 12: made-to-order items take a deposit, which is always paid online.
  const deposit = c.deposit_now;
  const due = c.amount_due ?? c.total;
  const codOk = !deposit && opts?.cod_available && (opts.cod_max_amount == null || Number(due) <= Number(opts.cod_max_amount))
    && (!guest || Number(due) <= Number(opts.guest_cod_limit));

  return (
    <form className="grid gap-8 md:grid-cols-[1fr_320px]" onSubmit={(e) => { e.preventDefault(); setPayError(null); place.mutate(); }}>
      <div className="grid content-start gap-6">
        <h1 className="text-3xl font-bold tracking-tight">Checkout</h1>
        {guest ? (
          <fieldset className="grid gap-2">
            <legend className="mb-2 text-lg font-semibold">Contact</legend>
            <p className="text-sm text-muted-foreground">
              Checking out as a guest. <Link className="underline" href="/login?next=/checkout">Sign in</Link> to use your saved addresses.
            </p>
            <label className="grid gap-1 text-sm">
              <span>Email</span>
              <input type="email" name="email" required autoComplete="email" className="rounded-md border border-border px-3 py-2"
                value={email} onChange={(e) => setEmail(e.target.value)} aria-invalid={fieldErrors.email ? true : undefined} />
              <span className="text-xs text-muted-foreground">We send your order link and updates here.</span>
              {fieldErrors.email ? <span role="alert" className="text-xs text-red-700">{fieldErrors.email.join(" ")}</span> : null}
            </label>
          </fieldset>
        ) : null}
        <fieldset className="grid gap-3">
          <legend className="mb-2 text-lg font-semibold">Delivery address</legend>
          {saved.map((a) => (
            <label key={a.id} className="flex gap-3 rounded-md border border-border p-3 text-sm">
              <input type="radio" name="address" checked={!useNew && chosen === a.id} onChange={() => setAddressId(a.id)} />
              <span><strong>{a.full_name}</strong> · {a.line1}, {a.city}, {a.state} {a.postal_code} · {a.phone}</span>
            </label>
          ))}
          {saved.length ? (
            <label className="flex gap-3 text-sm">
              <input type="radio" name="address" checked={useNew} onChange={() => setAddressId("new")} /> Use a new address
            </label>
          ) : null}
          {useNew ? (
            <div className="grid gap-3 md:grid-cols-2">
              {input("full_name", "Full name", { autoComplete: "name" })}
              {input("phone", "Mobile number", { autoComplete: "tel", inputMode: "tel" })}
              {input("line1", "House / flat, street", { autoComplete: "address-line1" })}
              {input("line2", "Area, locality (optional)", { autoComplete: "address-line2" })}
              {input("city", "City", { autoComplete: "address-level2" })}
              <label className="grid gap-1 text-sm">
                <span>State</span>
                <select className="rounded-md border border-border px-3 py-2" value={address.state} onChange={(e) => setAddress((s) => ({ ...s, state: e.target.value }))}>
                  <option value="">Choose…</option>
                  {(states.data ?? []).map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
                {err("state") ? <span className="text-xs text-red-700">{err("state")}</span> : null}
              </label>
              {input("postal_code", "PIN code", { autoComplete: "postal-code", inputMode: "numeric" })}
              {guest ? null : (
                <label className="flex items-center gap-2 self-end text-sm">
                  <input type="checkbox" checked={save} onChange={(e) => setSave(e.target.checked)} /> Save to my addresses
                </label>
              )}
            </div>
          ) : null}
        </fieldset>
        <fieldset className="grid gap-2">
          <legend className="mb-2 text-lg font-semibold">Payment</legend>
          {covered ? <p className="rounded-md border border-border p-3 text-sm" data-testid="paid-by-gift-card">Paid in full by gift card.</p> : null}
          {!covered && opts?.online_available ? (
            <label className="flex gap-3 rounded-md border border-border p-3 text-sm">
              <input type="radio" name="payment" checked={payMethod === "razorpay"} onChange={() => setMethod("razorpay")} />
              <span>Pay online (UPI, cards, netbanking)
                {opts.simulator ? <span className="ml-2 rounded bg-amber-100 px-1.5 text-xs text-amber-900">test mode: simulated payment</span> : null}
              </span>
            </label>
          ) : null}
          {!covered && opts?.cod_available ? (
            <label className={`flex gap-3 rounded-md border border-border p-3 text-sm ${codOk ? "" : "opacity-50"}`}>
              <input type="radio" name="payment" disabled={!codOk} checked={payMethod === "cod"} onChange={() => setMethod("cod")} />
              <span>Cash on delivery{deposit ? " (not for made-to-order items: their deposit is paid online)" : !codOk && guest ? (Number(opts.guest_cod_limit) > 0 ? ` (guests: up to ${formatMoney(opts.guest_cod_limit, currency)})` : " (sign in to use it)") : !codOk && opts.cod_max_amount ? ` (up to ${formatMoney(opts.cod_max_amount, currency)})` : ""}</span>
            </label>
          ) : null}
          <p className="text-xs text-muted-foreground">Card and UPI details are entered on Razorpay&apos;s secure page; this store never sees them.</p>
        </fieldset>
        {opts?.gst_enabled ? (
          <label className="grid gap-1 text-sm">
            <span>Business GSTIN (optional)</span>
            <input name="buyer_gstin" maxLength={15} autoComplete="off" className="rounded-md border border-border px-3 py-2 uppercase"
              value={gstin} onChange={(e) => setGstin(e.target.value.toUpperCase().replace(/\s/g, ""))} aria-describedby="gstin-hint" />
            <span id="gstin-hint" className="text-xs text-muted-foreground">Add it to claim input tax credit. It is printed on your tax invoice.</span>
            {fieldErrors.buyer_gstin ? <span role="alert" className="text-xs text-red-700">{fieldErrors.buyer_gstin.join(" ")}</span> : null}
          </label>
        ) : null}
        {opts?.whatsapp_updates ? (
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" name="whatsapp_opt_in" checked={whatsapp} onChange={(e) => setWhatsapp(e.target.checked)} className="mt-1" />
            <span>Send me updates about this order on WhatsApp (to the phone number above). Reply STOP any time to turn them off.</span>
          </label>
        ) : null}
        {opts?.marketing_email ? (
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" name="marketing_email" checked={offersEmail} onChange={(e) => setOffersEmail(e.target.checked)} className="mt-1" />
            <span>Email me offers and news. You can unsubscribe from any email.</span>
          </label>
        ) : null}
        {opts?.marketing_whatsapp ? (
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" name="marketing_whatsapp" checked={offersWhatsapp} onChange={(e) => setOffersWhatsapp(e.target.checked)} className="mt-1" />
            <span>WhatsApp me offers (to the phone number above). Reply STOP any time.</span>
          </label>
        ) : null}
        <label className="grid gap-1 text-sm">
          <span>Note for the store (optional)</span>
          <textarea maxLength={500} className="rounded-md border border-border px-3 py-2" value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
      </div>
      <aside className="grid content-start gap-3 rounded-lg border border-border p-5 text-sm" aria-label="Order summary">
        <h2 className="text-lg font-semibold">Order summary</h2>
        {c.lines.map((ln) => (
          <div key={ln.id} className="flex justify-between gap-3"><span>{ln.quantity} × {ln.product_name}</span><span>{formatMoney(ln.line_total, currency)}</span></div>
        ))}
        <div className="border-t border-border pt-3" />
        <DiscountLines cart={c} currency={currency} />
        <PointsChoice cart={c} currency={currency} />
        <div className="flex justify-between"><span>Shipping</span><span>{Number(c.shipping_total) ? formatMoney(c.shipping_total, currency) : "Free"}</span></div>
        <div className="flex justify-between text-base font-semibold"><span>Total</span><span>{formatMoney(c.total, currency)}</span></div>
        {opts?.gift_cards ? <GiftCardsBox cart={c} currency={currency} /> : null}
        {Number(c.gift_card_total ?? 0) > 0 ? (
          <div className="flex justify-between text-base font-semibold"><span>To pay</span><span data-testid="amount-due">{formatMoney(due, currency)}</span></div>
        ) : null}
        {deposit ? (
          <div className="grid gap-1 rounded-md bg-muted p-3" data-testid="deposit-summary">
            <div className="flex justify-between font-medium"><span>Pay now (deposit)</span><span>{formatMoney(deposit, currency)}</span></div>
            <div className="flex justify-between"><span>Pay later (balance)</span><span>{formatMoney(Number(c.total) - Number(deposit), currency)}</span></div>
            <p className="text-xs text-muted-foreground">Some items are made for you. We email you when the balance is due.</p>
          </div>
        ) : null}
        {place.error && !Object.keys(fieldErrors).length ? <p role="alert" className="text-red-700">{apiErrorText(place.error)}</p> : null}
        {place.error && Object.keys(fieldErrors).length ? <p role="alert" className="text-red-700">Please check the highlighted fields.</p> : null}
        {payError ? <p role="alert" className="text-red-700">{payError}</p> : null}
        <PolicyConsent policies={store.policies} />
        <button type="submit" disabled={place.isPending || c.problems.length > 0}
          className="rounded-md bg-primary px-4 py-2.5 font-medium text-primary-foreground disabled:opacity-50">
          {place.isPending ? "Placing order…" : (payMethod === "cod" || payMethod === "gift_card") && !deposit ? "Place order" : `Pay ${formatMoney(deposit ?? due, currency)}`}
        </button>
      </aside>
    </form>
  );
}

/** "By placing this order you agree to ..." with the store's published terms and refund policy. */
function PolicyConsent({ policies }: { policies: { kind: string; title: string }[] }) {
  const linked = policies.filter((p) => p.kind === "terms" || p.kind === "refund");
  if (!linked.length) return null;
  return (
    <p className="text-xs text-muted-foreground">
      By placing this order you agree to the{" "}
      {linked.map((p, i) => (
        <span key={p.kind}>
          {i > 0 ? " and the " : ""}
          <Link href={`/policies/${p.kind}`} target="_blank" className="underline">
            {p.title}
          </Link>
        </span>
      ))}
      .
    </p>
  );
}
