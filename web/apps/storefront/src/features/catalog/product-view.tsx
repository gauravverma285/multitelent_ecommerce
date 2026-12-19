"use client";

import { formatPrice, safeSrcset } from "@platform/sections";
import Link from "next/link";
import { useMemo, useState } from "react";

import type { PublicProduct } from "@/lib/server-api";
import { type VariantLike, choose, initialSelection, matchVariant, optionState } from "@/lib/variants";

import { AddToCart } from "@/features/cart/add-to-cart";
import { EarnPoints } from "@/features/marketing/loyalty";

import { CompareToggle } from "./compare";
import { WishlistButton } from "./wishlist-button";

const AVAILABILITY = {
  in_stock: { label: "In stock", cls: "text-green-700" },
  low_stock: { label: "Only a few left", cls: "text-amber-700" },
  out_of_stock: { label: "Out of stock", cls: "text-red-700" },
} as const;

type Stock = keyof typeof AVAILABILITY;

/** Gallery, variant choice, price and availability (client island of the product page). */
export function ProductView({ product, currency }: { product: PublicProduct; currency: string }) {
  const codes = product.variant_attributes.map((a) => a.code);
  const variants = product.variants as unknown as (VariantLike & PublicProduct["variants"][number])[];
  const [sel, setSel] = useState(() => initialSelection(variants, codes));
  const variant = matchVariant(variants, codes, sel) ?? variants[0];
  const images = useMemo(() => {
    const own = (variant?.image_urls ?? []).map((url) => ({ url, alt: product.name, srcset: "" }));
    return [...own, ...product.media].filter((m, i, all) => all.findIndex((x) => x.url === m.url) === i);
  }, [variant, product]);
  const [active, setActive] = useState(0);
  const image = images[Math.min(active, Math.max(images.length - 1, 0))];
  const stock = AVAILABILITY[(variant?.availability ?? product.availability) as Stock];
  const qty = variant ? variant.available_quantity : product.available_quantity;
  const sub = product.subscription_interval_count ?? 1;

  return (
    <div className="grid gap-8 md:grid-cols-2">
      <div className="grid gap-3">
        <div className="aspect-square overflow-hidden rounded-lg border border-border bg-muted">
          {image ? (
            // eslint-disable-next-line @next/next/no-img-element -- tenant media
            <img
              src={image.url}
              srcSet={safeSrcset(image.srcset)}
              sizes="(min-width: 768px) 50vw, 100vw"
              alt={image.alt}
              className="h-full w-full object-cover"
            />
          ) : (
            <div className="grid h-full place-items-center text-4xl text-muted-foreground" aria-hidden>
              {product.name.slice(0, 1)}
            </div>
          )}
        </div>
        {images.length > 1 ? (
          <div className="flex gap-2 overflow-x-auto" aria-label="Product images">
            {images.map((m, i) => (
              <button
                key={m.url}
                type="button"
                aria-label={`Show image ${i + 1}`}
                aria-pressed={i === active}
                onClick={() => setActive(i)}
                className="h-16 w-16 shrink-0 overflow-hidden rounded border border-border aria-pressed:ring-2 aria-pressed:ring-primary"
              >
                {/* eslint-disable-next-line @next/next/no-img-element -- tenant media */}
                <img src={m.url} srcSet={safeSrcset(m.srcset)} sizes="64px" alt="" className="h-full w-full object-cover" />
              </button>
            ))}
          </div>
        ) : null}
      </div>

      <div className="grid content-start gap-5">
        <div>
          {product.brand ? <p className="text-sm uppercase tracking-wide text-muted-foreground">{product.brand}</p> : null}
          <h1 className="text-3xl font-bold tracking-tight">{product.name}</h1>
          {product.sold_by ? (
            <p className="text-sm text-muted-foreground">
              Sold by <Link className="underline" href={`/s/${product.sold_by.slug}`}>{product.sold_by.name}</Link>
            </p>
          ) : null}
        </div>
        {product.promotion ? (
          <p className="w-fit rounded-md bg-red-50 px-3 py-1 text-sm font-medium text-red-800" data-testid="promotion">
            Sale: {product.promotion.label}, applied in your cart
            {product.promotion.ends_at ? ` · ends ${new Date(product.promotion.ends_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}` : ""}
          </p>
        ) : null}
        <p className="flex items-baseline gap-3 text-2xl">
          <span data-testid="price">{formatPrice(variant?.price ?? product.price_min, currency)}</span>
          {variant?.compare_at_price ? (
            <s className="text-base text-muted-foreground">{formatPrice(variant.compare_at_price, currency)}</s>
          ) : null}
        </p>
        {product.variant_attributes.map((attr) => (
          <fieldset key={attr.code} className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">
              {attr.name}: <span className="font-normal">{attr.options.find((o) => o.value === sel[attr.code])?.label}</span>
            </legend>
            <div className="flex flex-wrap gap-2">
              {attr.options.map((o) => {
                const state = optionState(variants, codes, sel, attr.code, o.value);
                const selected = sel[attr.code] === o.value;
                const note = state === "sold_out" ? " (sold out)" : state === "unavailable" ? " (unavailable)" : "";
                return (
                  <button
                    key={o.value}
                    type="button"
                    aria-pressed={selected}
                    disabled={state === "unavailable"}
                    aria-label={`${attr.name} ${o.label}${note}`}
                    onClick={() => {
                      setSel((s) => choose(variants, codes, s, attr.code, o.value));
                      setActive(0);
                    }}
                    className={`flex items-center gap-2 rounded-md border px-3 py-1.5 text-sm disabled:opacity-40 ${
                      selected ? "border-primary ring-1 ring-primary" : "border-border"
                    } ${state === "sold_out" ? "line-through" : ""}`}
                  >
                    {o.swatch ? (
                      <span aria-hidden className="inline-block h-4 w-4 rounded-full border border-border" style={{ background: o.swatch }} />
                    ) : null}
                    {o.label}
                  </button>
                );
              })}
            </div>
          </fieldset>
        ))}
        <p role="status" className={`text-sm font-medium ${stock.cls}`}>
          {stock.label}
          {qty !== null && qty !== undefined && variant?.availability !== "out_of_stock" ? ` · ${qty} available` : ""}
        </p>
        {product.is_subscription ? (
          <p className="text-sm">
            Subscription: every {sub > 1 ? `${sub} ${product.subscription_interval}s` : product.subscription_interval}
            {product.subscription_cycles ? `, ${product.subscription_cycles} payments` : ", until cancelled"}.
          </p>
        ) : null}
        {product.is_made_to_order ? <p className="text-sm">Made to order: ships in about {product.lead_time_days} days.</p> : null}
        {product.is_customizable ? <p className="text-sm">You can personalise this item at checkout.</p> : null}
        {product.is_downloadable ? <p className="text-sm">Digital download, available right after purchase.</p> : null}
        <EarnPoints amount={variant?.price ?? product.price_min} />
        <AddToCart
          variantId={variant?.id}
          soldOut={(variant?.availability ?? product.availability) === "out_of_stock"}
          fields={product.customization_fields as unknown as { id: string; label: string; kind: string; is_required: boolean; max_length: number }[]}
        />
        <div>
          <WishlistButton productId={product.id} slug={product.slug} />
          <CompareToggle id={product.id} name={product.name} />
        </div>
      </div>
    </div>
  );
}
