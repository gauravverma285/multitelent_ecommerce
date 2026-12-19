"use client";

import Link from "next/link";
import { useState } from "react";

import { useCustomer } from "@/features/auth/hooks";
import { RecentlyViewedStrip } from "@/features/catalog/recently-viewed";
import { EarnPoints } from "@/features/marketing/loyalty";
import { splitDiscount, pointsChoiceLabel } from "@/lib/loyalty";
import { useStore } from "@/features/store/store-context";

import { apiErrorText, formatMoney, useCart, useCartMutations, useCheckoutOptions } from "./hooks";

const PROBLEM = { unavailable: "No longer available", out_of_stock: "Out of stock" } as const;

export function CartView() {
  const store = useStore();
  const currency = store.tenant.currency;
  const { customer } = useCustomer();
  const guestOk = Boolean(useCheckoutOptions().data?.guest_checkout);
  const cart = useCart();
  const { setQuantity, remove } = useCartMutations();
  const [code, setCode] = useState("");
  if (cart.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const c = cart.data;
  if (!c || c.lines.length === 0) {
    return (
      <div className="grid gap-4 py-10 text-center">
        <h1 className="text-3xl font-bold tracking-tight">Your cart is empty</h1>
        <p><Link className="underline" href="/search">Browse products</Link></p>
        <div className="text-left"><RecentlyViewedStrip /></div>
      </div>
    );
  }
  const blocked = c.problems.length > 0;
  return (
    <>
      <div className="grid gap-8 md:grid-cols-[1fr_320px]">
        <div className="grid content-start gap-4">
          <h1 className="text-3xl font-bold tracking-tight">Cart</h1>
          <ul aria-label="Cart items" className="grid gap-3">
            {c.lines.map((ln) => (
              <li key={ln.id} className="flex gap-4 rounded-lg border border-border p-3">
                {ln.image_url ? (
                  // eslint-disable-next-line @next/next/no-img-element -- tenant media
                  <img src={ln.image_url} alt="" className="h-20 w-20 rounded object-cover" />
                ) : <div className="h-20 w-20 rounded bg-muted" aria-hidden />}
                <div className="grid flex-1 gap-1 text-sm">
                  <Link href={`/p/${ln.product_slug}`} className="font-medium hover:underline">{ln.product_name}</Link>
                  {ln.variant_label ? <span className="text-muted-foreground">{ln.variant_label}</span> : null}
                  {ln.customization.map((x) => <span key={x.label} className="text-xs">{x.label}: {x.value}</span>)}
                  {ln.status !== "ok" ? <span className="font-medium text-red-700">{PROBLEM[ln.status as keyof typeof PROBLEM]}</span> : null}
                  <div className="flex items-center gap-3">
                    <label className="flex items-center gap-1">
                      <span className="sr-only">Quantity of {ln.product_name}</span>
                      <select value={ln.quantity} disabled={setQuantity.isPending} aria-label={`Quantity of ${ln.product_name}`}
                        onChange={(e) => setQuantity.mutate({ id: ln.id, quantity: Number(e.target.value) })}
                        className="rounded-md border border-border px-2 py-1">
                        {Array.from({ length: Math.max(10, ln.quantity) }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
                      </select>
                    </label>
                    <button type="button" className="underline" onClick={() => remove.mutate(ln.id)} aria-label={`Remove ${ln.product_name}`}>Remove</button>
                  </div>
                </div>
                <div className="text-right text-sm font-medium">{formatMoney(ln.line_total, currency)}</div>
              </li>
            ))}
          </ul>
          {setQuantity.error || remove.error ? <p role="alert" className="text-sm text-red-700">{apiErrorText(setQuantity.error ?? remove.error)}</p> : null}
        </div>
        <aside className="grid content-start gap-3 rounded-lg border border-border p-5 text-sm" aria-label="Order summary">
          <h2 className="text-lg font-semibold">Summary</h2>
          <div className="flex justify-between"><span>Subtotal</span><span>{formatMoney(c.subtotal, currency)}</span></div>
          <DiscountLines cart={c} currency={currency} />
          <div className="flex justify-between"><span>Shipping</span><span>{Number(c.shipping_total) ? formatMoney(c.shipping_total, currency) : "Free"}</span></div>
          <div className="flex justify-between border-t border-border pt-3 text-base font-semibold"><span>Total</span><span data-testid="cart-total">{formatMoney(c.total, currency)}</span></div>
          <EarnPoints amount={Number(c.subtotal) - Number(c.discount_total ?? 0)} />
          <CouponForm code={code} setCode={setCode} cart={c} />
          <PointsChoice cart={c} currency={currency} />
          <p className="text-xs text-muted-foreground">Prices include taxes.</p>
          {blocked ? <p className="text-red-700">Remove unavailable items to continue.</p> : null}
          {blocked ? (
            <span className="rounded-md bg-primary px-4 py-2.5 text-center font-medium text-primary-foreground opacity-50">Checkout</span>
          ) : (
            <Link href={customer || guestOk ? "/checkout" : "/login?next=/checkout"} className="rounded-md bg-primary px-4 py-2.5 text-center font-medium text-primary-foreground">
              {customer || guestOk ? "Checkout" : "Sign in to check out"}
            </Link>
          )}
        </aside>
      </div>
      <RecentlyViewedStrip />
    </>
  );
}

type CartData = NonNullable<ReturnType<typeof useCart>["data"]>;

/** Discount rows shared by the cart and checkout summaries (amounts always come from the server). */
export function DiscountLines({ cart, currency }: { cart: CartData; currency: string }) {
  const label = cart.coupon ? (cart.coupon.code ? `Discount (${cart.coupon.code})` : cart.coupon.name) : "Discount";
  const parts = splitDiscount(cart.discount_total, cart.points_discount);
  return (
    <>
      {parts.coupon ? (
        <div className="flex justify-between text-green-700"><span>{label}</span><span data-testid="cart-discount">−{formatMoney(parts.coupon, currency)}</span></div>
      ) : null}
      {parts.points ? (
        <div className="flex justify-between text-green-700"><span>Points</span><span data-testid="points-discount">−{formatMoney(parts.points, currency)}</span></div>
      ) : null}
      {Number(cart.shipping_discount) ? (
        <div className="flex justify-between text-green-700"><span>{cart.coupon?.code ? `Free shipping (${cart.coupon.code})` : "Free shipping"}</span><span>−{formatMoney(cart.shipping_discount, currency)}</span></div>
      ) : null}
    </>
  );
}

/** "Use N points": the amount is decided by the server (whole balance up to the store's limit). */
export function PointsChoice({ cart, currency }: { cart: CartData; currency: string }) {
  const { setPoints } = useCartMutations();
  const p = cart.points;
  if (!p || p.available <= 0) return null;
  if (!p.usable && !p.using) {
    return <p className="text-muted-foreground" data-testid="points-problem">You have {p.available.toLocaleString("en-IN")} points. {p.problem}</p>;
  }
  return (
    <div className="grid gap-1">
      <label className="flex items-start gap-2">
        <input type="checkbox" className="mt-1" checked={p.using} disabled={setPoints.isPending}
          onChange={(e) => setPoints.mutate(e.target.checked)} />
        <span>{pointsChoiceLabel(p.usable, formatMoney(p.value, currency))}<span className="block text-xs text-muted-foreground">You have {p.available.toLocaleString("en-IN")} points.</span></span>
      </label>
      {setPoints.error ? <p role="alert" className="text-red-700">{apiErrorText(setPoints.error)}</p> : null}
    </div>
  );
}

/** Gift cards entered at checkout: what each pays, and the code box. Amounts come from the
 * server (the card that expires first pays first). */
export function GiftCardsBox({ cart, currency }: { cart: CartData; currency: string }) {
  const { addGiftCard, removeGiftCard } = useCartMutations();
  const [code, setCode] = useState("");
  const cards = cart.gift_cards ?? [];
  return (
    <div className="grid gap-2" aria-label="Gift cards" role="group">
      {cards.map((g) => (
        <div key={g.id} className="grid gap-0.5">
          <div className="flex items-center justify-between gap-2 text-green-700">
            <span>Gift card <span className="font-mono">•••• {g.last4}</span></span>
            <span data-testid="gift-card-applied">−{formatMoney(g.applied, currency)}</span>
          </div>
          <div className="flex justify-between text-xs text-muted-foreground">
            {g.problem ? <span role="alert" className="text-red-700">{g.problem}</span> : <span>{formatMoney(g.balance, currency)} on the card</span>}
            <button type="button" className="underline" disabled={removeGiftCard.isPending} onClick={() => removeGiftCard.mutate(g.id)}>Remove</button>
          </div>
        </div>
      ))}
      <div className="grid gap-1">
        <label htmlFor="gift-card-code">Gift card code</label>
        <span className="flex gap-2">
          <input id="gift-card-code" className="min-w-0 flex-1 rounded-md border border-border px-3 py-2 font-mono uppercase" value={code} autoComplete="off"
            spellCheck={false} placeholder="XXXX-XXXX-XXXX-XXXX" maxLength={24} onChange={(e) => setCode(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (code.trim()) addGiftCard.mutate(code.trim(), { onSuccess: () => setCode("") }); } }} />
          <button type="button" className="rounded-md border border-border px-3" disabled={addGiftCard.isPending || !code.trim()}
            onClick={() => addGiftCard.mutate(code.trim(), { onSuccess: () => setCode("") })}>Apply</button>
        </span>
        {addGiftCard.error ? <p role="alert" className="text-red-700">{apiErrorText(addGiftCard.error)}</p> : null}
      </div>
    </div>
  );
}

function CouponForm({ code, setCode, cart }: { code: string; setCode: (v: string) => void; cart: CartData }) {
  const { applyCoupon, removeCoupon } = useCartMutations();
  if (cart.coupon_code) {
    return (
      <div className="grid gap-1 rounded-md bg-muted/50 p-3">
        <p>Code <strong>{cart.coupon_code}</strong> applied{cart.coupon?.description ? `: ${cart.coupon.description}` : "."}</p>
        {cart.coupon_problem ? <p role="alert" className="text-red-700">{cart.coupon_problem}</p> : null}
        <button type="button" className="justify-self-start underline" disabled={removeCoupon.isPending} onClick={() => removeCoupon.mutate()}>Remove code</button>
      </div>
    );
  }
  return (
    <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); if (code.trim()) applyCoupon.mutate(code.trim(), { onSuccess: () => setCode("") }); }}>
      <label className="grid gap-1">
        <span>Discount code</span>
        <span className="flex gap-2">
          <input className="min-w-0 flex-1 rounded-md border border-border px-3 py-2 uppercase" value={code} autoComplete="off"
            onChange={(e) => setCode(e.target.value)} aria-invalid={applyCoupon.isError || undefined} />
          <button type="submit" className="rounded-md border border-border px-3" disabled={applyCoupon.isPending}>Apply</button>
        </span>
      </label>
      {applyCoupon.error ? <p role="alert" className="text-red-700">{apiErrorText(applyCoupon.error)}</p> : null}
      {cart.coupon?.automatic ? <p className="text-green-700">Offer applied automatically: {cart.coupon.name}</p> : null}
    </form>
  );
}
