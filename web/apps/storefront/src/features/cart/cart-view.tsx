"use client";

import Link from "next/link";

import { useCustomer } from "@/features/auth/hooks";
import { useStore } from "@/features/store/store-context";

import { apiErrorText, formatMoney, useCart, useCartMutations } from "./hooks";

const PROBLEM = { unavailable: "No longer available", out_of_stock: "Out of stock" } as const;

export function CartView() {
  const store = useStore();
  const currency = store.tenant.currency;
  const { customer } = useCustomer();
  const cart = useCart();
  const { setQuantity, remove } = useCartMutations();
  if (cart.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const c = cart.data;
  if (!c || c.lines.length === 0) {
    return (
      <div className="grid gap-4 py-10 text-center">
        <h1 className="text-3xl font-bold tracking-tight">Your cart is empty</h1>
        <p><Link className="underline" href="/search">Browse products</Link></p>
      </div>
    );
  }
  const blocked = c.problems.length > 0;
  return (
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
        <div className="flex justify-between"><span>Shipping</span><span>{Number(c.shipping_total) ? formatMoney(c.shipping_total, currency) : "Free"}</span></div>
        <div className="flex justify-between border-t border-border pt-3 text-base font-semibold"><span>Total</span><span data-testid="cart-total">{formatMoney(c.total, currency)}</span></div>
        <p className="text-xs text-muted-foreground">Prices include taxes.</p>
        {blocked ? <p className="text-red-700">Remove unavailable items to continue.</p> : null}
        {blocked ? (
          <span className="rounded-md bg-primary px-4 py-2.5 text-center font-medium text-primary-foreground opacity-50">Checkout</span>
        ) : (
          <Link href={customer ? "/checkout" : "/login?next=/checkout"} className="rounded-md bg-primary px-4 py-2.5 text-center font-medium text-primary-foreground">
            {customer ? "Checkout" : "Sign in to check out"}
          </Link>
        )}
      </aside>
    </div>
  );
}
