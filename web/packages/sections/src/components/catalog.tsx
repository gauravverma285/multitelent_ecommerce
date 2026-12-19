/**
 * Catalog sections and the shared product card. Plain server-compatible components: the data
 * arrives in ``ctx.catalog`` (fetched by the storefront or the builder preview).
 */
import type { CSSProperties } from "react";

import { safeImage, safeSrcset } from "../style";
import type { CategoryCardData, ProductCardData, RenderContext } from "../types";
import { type SectionProps, Heading, Inner, num, str } from "./util";

export function formatPrice(amount: string | number | null | undefined, currency = "INR"): string {
  if (amount === null || amount === undefined || amount === "") return "";
  const n = typeof amount === "number" ? amount : Number(amount);
  if (!Number.isFinite(n)) return "";
  try {
    return new Intl.NumberFormat("en-IN", { style: "currency", currency, maximumFractionDigits: 2 }).format(n);
  } catch {
    return `${n.toFixed(2)} ${currency}`;
  }
}

export function priceLabel(p: Pick<ProductCardData, "price_min" | "price_max">, currency?: string): string {
  if (!p.price_min) return "";
  const lo = formatPrice(p.price_min, currency);
  return p.price_max && p.price_max !== p.price_min ? `From ${lo}` : lo;
}

const productHref = (ctx: RenderContext, slug: string) => (ctx.productHref ? ctx.productHref(slug) : `/p/${encodeURIComponent(slug)}`);
const categoryHref = (ctx: RenderContext, slug: string) => (ctx.categoryHref ? ctx.categoryHref(slug) : `/c/${encodeURIComponent(slug)}`);

/** Product card used by builder sections and the storefront's category / search grids. */
export function ProductCard({ product, ctx }: { product: ProductCardData; ctx: RenderContext }) {
  const image = safeImage(product.image_url ?? "");
  const srcSet = image ? safeSrcset(product.image_srcset) : undefined;
  const out = product.availability === "out_of_stock";
  const body = (
    <>
      <div className="cp-product-media">
        {image ? (
          // eslint-disable-next-line @next/next/no-img-element -- tenant media; next/image needs per-host config
          <img
            src={image}
            srcSet={srcSet}
            sizes={srcSet ? "(min-width: 1024px) 25vw, (min-width: 640px) 33vw, 50vw" : undefined}
            alt={product.name}
            loading="lazy"
            className="cp-media"
          />
        ) : (
          <div className="cp-media cp-placeholder" aria-hidden>
            {product.name.slice(0, 1)}
          </div>
        )}
        {out ? <span className="cp-badge">Out of stock</span> : null}
        {product.promotion && !out ? <span className="cp-badge cp-badge-sale">{product.promotion.label}</span> : null}
      </div>
      <p className="cp-product-name">{product.name}</p>
      <p className="cp-price">
        <span>{priceLabel(product, ctx.currency)}</span>
        {product.compare_at_price ? <s className="cp-muted">{formatPrice(product.compare_at_price, ctx.currency)}</s> : null}
      </p>
    </>
  );
  if (ctx.editing) return <div className="cp-card cp-product">{body}</div>;
  const link = (
    <a className="cp-card cp-product" href={productHref(ctx, product.slug)} aria-label={`${product.name}${out ? " (out of stock)" : ""}`}>
      {body}
    </a>
  );
  // An action (a control) cannot sit inside the link, so it goes beside it.
  return ctx.cardAction ? (
    <div className="cp-product-wrap">
      {link}
      {ctx.cardAction(product)}
    </div>
  ) : link;
}

function Placeholders({ count }: { count: number }) {
  return (
    <>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="cp-card">
          <div className="cp-media cp-placeholder">Product</div>
          <p style={{ marginTop: "0.5rem" }}>Product name</p>
          <p className="cp-muted">₹0.00</p>
        </div>
      ))}
    </>
  );
}

function emptyNote(sectionType: string | undefined): string {
  return sectionType === "best_sellers"
    ? "Best sellers appear once your store has orders."
    : "No matching active products yet. Add products, or change the category / products above.";
}

export function ProductList({ settings: s, ctx, sectionId, sectionType }: SectionProps) {
  const products = (sectionId && ctx.catalog?.products[sectionId]) || [];
  if (!products.length && !ctx.editing) return null;
  return (
    <Inner>
      <Heading text={s.heading} />
      <div className="cp-grid" style={{ "--cols": str(s.columns) || "4" } as CSSProperties}>
        {products.length ? products.map((p) => <ProductCard key={p.id} product={p} ctx={ctx} />) : <Placeholders count={Math.min(num(s.limit, 8), 8)} />}
      </div>
      {!products.length ? <p className="cp-muted" style={{ fontSize: "0.8rem" }}>{emptyNote(sectionType)}</p> : null}
    </Inner>
  );
}

export function ProductCarousel({ settings: s, ctx, sectionId, sectionType }: SectionProps) {
  const products = (sectionId && ctx.catalog?.products[sectionId]) || [];
  if (!products.length && !ctx.editing) return null;
  const empty = sectionType === "product_carousel" && str(s.source) === "best_sellers" ? "best_sellers" : sectionType;
  return (
    <Inner>
      <Heading text={s.heading} />
      <div className="cp-carousel" role="list">
        {products.length
          ? products.map((p) => (
              <div key={p.id} role="listitem">
                <ProductCard product={p} ctx={ctx} />
              </div>
            ))
          : <Placeholders count={Math.min(num(s.limit, 10), 6)} />}
      </div>
      {!products.length ? <p className="cp-muted" style={{ fontSize: "0.8rem" }}>{emptyNote(empty)}</p> : null}
    </Inner>
  );
}

type Item = { title?: unknown; image?: unknown; url?: unknown };

export function CategoryGrid({ settings: s, ctx }: SectionProps) {
  const automatic = str(s.source) !== "manual";
  const cats: CategoryCardData[] = automatic ? (ctx.catalog?.categories ?? []).filter((c) => !c.parent).slice(0, 12) : [];
  const manual = automatic ? [] : (Array.isArray(s.items) ? (s.items as Item[]) : []);
  const cards = automatic
    ? cats.map((c) => ({ key: c.id, title: c.name, image: c.image_url ?? "", href: categoryHref(ctx, c.slug) }))
    : manual.map((m, i) => ({ key: String(i), title: str(m.title), image: str(m.image), href: str(m.url) }));
  if (!cards.length && !ctx.editing) return null;
  const circles = str(s.style) === "circles";
  return (
    <Inner>
      <Heading text={s.heading} />
      <div className={circles ? "cp-cats-circles" : "cp-grid"} style={{ "--cols": str(s.columns) || "3" } as CSSProperties}>
        {(cards.length ? cards : [1, 2, 3].map((i) => ({ key: String(i), title: "Category", image: "", href: "" }))).map((c) => {
          const image = safeImage(c.image);
          const inner = (
            <>
              {image ? (
                // eslint-disable-next-line @next/next/no-img-element -- tenant media
                <img src={image} alt="" loading="lazy" className="cp-media" />
              ) : circles ? (
                // No letter in the circle: an intentionally blank frame for the store's photo.
                <div className="cp-media cp-blank-circle" aria-hidden />
              ) : (
                <div className="cp-media cp-placeholder" aria-hidden>{c.title.slice(0, 1)}</div>
              )}
              <strong style={{ display: "block", marginTop: "0.5rem" }}>{c.title || "Category"}</strong>
            </>
          );
          return ctx.editing || !c.href ? (
            <div key={c.key} className="cp-card">{inner}</div>
          ) : (
            <a key={c.key} className="cp-card" href={c.href}>{inner}</a>
          );
        })}
      </div>
      {!cards.length ? (
        <p className="cp-muted" style={{ fontSize: "0.8rem" }}>
          {automatic ? "Your top-level categories appear here once you create them." : "Add categories in the settings."}
        </p>
      ) : null}
    </Inner>
  );
}
