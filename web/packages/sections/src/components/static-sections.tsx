import type { CSSProperties, ReactNode } from "react";

import type { Block, RenderContext } from "../types";
import {
  Button,
  Heading,
  Img,
  Link,
  Paragraphs,
  type Settings,
  bool,
  list,
  num,
  str,
} from "./util";

export interface SectionProps {
  settings: Settings;
  blocks: Block[];
  ctx: RenderContext;
}

const Inner = ({ children, style }: { children: ReactNode; style?: CSSProperties }) => (
  <div className="cp-inner" style={style}>
    {children}
  </div>
);

export function AnnouncementBar({ settings: s, ctx }: SectionProps) {
  return (
    <Inner>
      <p>
        {str(s.text)}{" "}
        {str(s.label) ? (
          <Link href={s.url} ctx={ctx}>
            <strong style={{ textDecoration: "underline" }}>{str(s.label)}</strong>
          </Link>
        ) : null}
      </p>
    </Inner>
  );
}

export function Header({ settings: s, ctx }: SectionProps) {
  return (
    <Inner>
      <div className={`cp-header ${bool(s.sticky) && !ctx.editing ? "cp-sticky" : ""}`}>
        <Link href="/" ctx={ctx}>
          <span style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
            <Img src={s.logo} alt={ctx.storeName} className="cp-logo" ctx={{ ...ctx, editing: false }} />
            {bool(s.show_store_name) ? <strong style={{ fontSize: "1.25rem" }}>{ctx.storeName}</strong> : null}
          </span>
        </Link>
        <nav aria-label="Main">
          {list(s.menu).map((item, i) => (
            <Link key={i} href={item.url} ctx={ctx}>
              {str(item.label)}
            </Link>
          ))}
        </nav>
        <nav aria-label="Account">
          {bool(s.show_account) ? (
            <Link href="/account" ctx={ctx}>
              Account
            </Link>
          ) : null}
          {bool(s.show_cart) ? (
            <Link href="/cart" ctx={ctx}>
              Cart
            </Link>
          ) : null}
        </nav>
      </div>
    </Inner>
  );
}

export function Navigation({ settings: s, ctx }: SectionProps) {
  return (
    <Inner>
      <nav
        className="cp-nav"
        aria-label="Section navigation"
        style={{ justifyContent: str(s.layout) === "centered" ? "center" : "flex-start" }}
      >
        {list(s.items).map((item, i) => (
          <Link key={i} href={item.url} ctx={ctx}>
            {str(item.label)}
          </Link>
        ))}
      </nav>
    </Inner>
  );
}

const HERO_HEIGHT = { sm: "280px", md: "420px", lg: "600px" } as const;

export function HeroBanner({ settings: s, ctx }: SectionProps) {
  const image = str(s.image);
  const height = HERO_HEIGHT[(str(s.height) as keyof typeof HERO_HEIGHT) || "md"] ?? HERO_HEIGHT.md;
  return (
    <div className="cp-hero" style={{ "--hero-h": height } as CSSProperties}>
      {image ? (
        <>
          <Img src={image} alt="" className="" ctx={ctx} />
          <div className="cp-hero-overlay" style={{ opacity: num(s.overlay, 30) / 100 }} />
        </>
      ) : null}
      <div className={`cp-hero-body ${image ? "cp-on-image" : ""}`}>
        <Heading text={s.heading} as="h1" />
        <Paragraphs text={s.subheading} className="cp-muted" />
        <div className="cp-row">
          <Button label={s.button_label} url={s.button_url} ctx={ctx} />
        </div>
      </div>
    </div>
  );
}

export function CategoryGrid({ settings: s, ctx }: SectionProps) {
  const items = list(s.items);
  return (
    <Inner>
      <Heading text={s.heading} />
      <div className="cp-grid" style={{ "--cols": str(s.columns) || "3" } as CSSProperties}>
        {(items.length || !ctx.editing ? items : [{}, {}, {}]).map((item, i) => (
          <Link key={i} href={item.url} ctx={ctx} className="cp-card">
            <Img src={item.image} alt={str(item.title)} ctx={ctx} placeholder="Category image" />
            <strong style={{ display: "block", marginTop: "0.5rem" }}>{str(item.title) || "Category"}</strong>
          </Link>
        ))}
      </div>
    </Inner>
  );
}

/**
 * Product-driven sections. The catalog arrives in Phase 5: until then the builder shows
 * placeholder cards and the storefront renders nothing for these sections.
 */
export function ProductList({ settings: s, ctx }: SectionProps) {
  if (!ctx.editing) return null;
  const count = Math.min(num(s.limit, 8), 8);
  return (
    <Inner>
      <Heading text={s.heading} />
      <div className="cp-grid" style={{ "--cols": str(s.columns) || "4" } as CSSProperties}>
        {Array.from({ length: count }, (_, i) => (
          <div key={i} className="cp-card">
            <div className="cp-media cp-placeholder">Product</div>
            <p style={{ marginTop: "0.5rem" }}>Product name</p>
            <p className="cp-muted">₹0.00</p>
          </div>
        ))}
      </div>
      <p className="cp-muted" style={{ fontSize: "0.8rem" }}>
        Products appear here once your catalog is set up.
      </p>
    </Inner>
  );
}

export function PromotionalBanner({ settings: s, ctx }: SectionProps) {
  return (
    <Inner>
      <div className={`cp-promo ${str(s.layout) === "right" ? "cp-image-right" : ""}`}>
        <Img src={s.image} alt="" ctx={ctx} placeholder="Promotion image" />
        <div style={{ display: "grid", gap: "1rem" }}>
          <Heading text={s.heading} />
          <Paragraphs text={s.text} />
          <div className="cp-row">
            <Button label={s.button_label} url={s.button_url} ctx={ctx} />
          </div>
        </div>
      </div>
    </Inner>
  );
}

/**
 * Stored values are normalised by the backend ("youtube:<id>", "vimeo:<id>", "mp4:<url>").
 * In the editor a just-typed link is not normalised yet, so parse plain links the same way.
 */
export function normaliseVideo(value: string): string {
  if (/^(youtube|vimeo|mp4):/.test(value)) return value;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return "";
  }
  const host = url.hostname.toLowerCase();
  if (["youtube.com", "www.youtube.com", "m.youtube.com"].includes(host)) {
    const id = url.searchParams.get("v") ?? (url.pathname.match(/^\/(?:embed|shorts)\/([^/]+)/)?.[1] ?? "");
    return `youtube:${id}`;
  }
  if (host === "youtu.be") return `youtube:${url.pathname.slice(1)}`;
  if (["vimeo.com", "www.vimeo.com", "player.vimeo.com"].includes(host)) {
    return `vimeo:${url.pathname.replace(/\/$/, "").split("/").pop() ?? ""}`;
  }
  if (url.protocol === "https:" && url.pathname.toLowerCase().endsWith(".mp4")) return `mp4:${url.href}`;
  return "";
}

function VideoEmbed({ value: raw, autoplay, title }: { value: string; autoplay: boolean; title: string }) {
  const value = normaliseVideo(raw);
  const [provider, ...rest] = value.split(":");
  const id = rest.join(":");
  if (provider === "youtube" && /^[A-Za-z0-9_-]{11}$/.test(id)) {
    const q = autoplay ? "?autoplay=1&mute=1&playsinline=1" : "";
    return (
      <iframe
        title={title || "Video"}
        src={`https://www.youtube-nocookie.com/embed/${id}${q}`}
        allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
        loading="lazy"
        referrerPolicy="strict-origin-when-cross-origin"
      />
    );
  }
  if (provider === "vimeo" && /^\d{6,12}$/.test(id)) {
    const q = autoplay ? "?autoplay=1&muted=1" : "";
    return (
      <iframe
        title={title || "Video"}
        src={`https://player.vimeo.com/video/${id}${q}`}
        allow="autoplay; fullscreen; picture-in-picture"
        loading="lazy"
      />
    );
  }
  if (provider === "mp4" && id.startsWith("https://")) {
    return <video src={id} controls muted={autoplay} autoPlay={autoplay} playsInline loop={autoplay} />;
  }
  return null;
}

export function VideoSection({ settings: s, ctx }: SectionProps) {
  const value = str(s.video);
  return (
    <Inner>
      <Heading text={s.heading} />
      {value ? (
        <div className="cp-video" style={ctx.editing ? { pointerEvents: "none" } : undefined}>
          <VideoEmbed value={value} autoplay={bool(s.autoplay) && !ctx.editing} title={str(s.heading)} />
        </div>
      ) : ctx.editing ? (
        <div className="cp-video cp-placeholder" style={{ color: "#a1a1aa" }}>
          Add a YouTube, Vimeo or .mp4 link
        </div>
      ) : null}
      {str(s.caption) ? <p className="cp-muted">{str(s.caption)}</p> : null}
    </Inner>
  );
}

export function Testimonials({ settings: s, ctx }: SectionProps) {
  return (
    <Inner>
      <Heading text={s.heading} />
      <div className="cp-grid" style={{ "--cols": 3 } as CSSProperties}>
        {list(s.items).map((t, i) => (
          <figure key={i} className="cp-quote" style={{ margin: 0 }}>
            <span className="cp-stars" aria-label={`${num(t.rating, 5)} out of 5`}>
              {"★".repeat(Math.max(1, Math.min(5, num(t.rating, 5))))}
            </span>
            <blockquote style={{ margin: 0 }}>
              <Paragraphs text={t.quote} />
            </blockquote>
            <figcaption style={{ display: "flex", alignItems: "center", gap: "0.6rem" }}>
              <Img src={t.avatar} alt="" className="cp-avatar" ctx={{ ...ctx, editing: false }} />
              <span>
                <strong>{str(t.author)}</strong>
                {str(t.role) ? <span className="cp-muted"> · {str(t.role)}</span> : null}
              </span>
            </figcaption>
          </figure>
        ))}
      </div>
    </Inner>
  );
}

export function BrandLogos({ settings: s, ctx }: SectionProps) {
  const logos = list(s.logos);
  return (
    <Inner>
      <Heading text={s.heading} />
      <div className={`cp-logos ${bool(s.grayscale) ? "cp-grayscale" : ""}`}>
        {logos.length === 0 && ctx.editing ? <span className="cp-muted">Add brand logos</span> : null}
        {logos.map((l, i) => (
          <Link key={i} href={l.url} ctx={ctx}>
            <Img src={l.image} alt={str(l.name)} className="" ctx={ctx} placeholder={str(l.name) || "Logo"} />
          </Link>
        ))}
      </div>
    </Inner>
  );
}

const SOCIAL_LABEL: Record<string, string> = {
  instagram: "Instagram", facebook: "Facebook", x: "X", youtube: "YouTube", linkedin: "LinkedIn", pinterest: "Pinterest",
};

export function Footer({ settings: s, ctx }: SectionProps) {
  const columns = list(s.columns);
  return (
    <Inner>
      <footer className="cp-footer" style={{ display: "grid", gap: "1.5rem" }}>
        <div className="cp-footer-cols" style={{ "--cols": Math.max(1, columns.length) } as CSSProperties}>
          {columns.map((col, i) => (
            <div key={i}>
              <strong>{str(col.title)}</strong>
              <ul>
                {list(col.links).map((l, j) => (
                  <li key={j}>
                    <Link href={l.url} ctx={ctx}>
                      {str(l.label)}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        <div className="cp-row" style={{ justifyContent: "space-between" }}>
          <small className="cp-muted">{str(s.copyright)}</small>
          <span className="cp-row">
            {list(s.social).map((n, i) => (
              <Link key={i} href={n.url} ctx={ctx}>
                {SOCIAL_LABEL[str(n.network)] ?? str(n.network)}
              </Link>
            ))}
          </span>
        </div>
      </footer>
    </Inner>
  );
}

export function RichText({ settings: s, ctx }: SectionProps) {
  return (
    <Inner>
      <Heading text={s.heading} />
      <Paragraphs text={s.body} />
      <div className="cp-row">
        <Button label={s.button_label} url={s.button_url} ctx={ctx} />
      </div>
    </Inner>
  );
}

export function Columns({ settings: s, blocks, ctx }: SectionProps) {
  return (
    <Inner>
      <Heading text={s.heading} />
      <div className="cp-grid" style={{ "--cols": str(s.count) || "3" } as CSSProperties}>
        {blocks.length === 0 && ctx.editing ? (
          <div className="cp-placeholder cp-muted" style={{ padding: "2rem" }}>
            Add text, image or button blocks
          </div>
        ) : null}
        {blocks.map((b) => (
          <div key={b.id} data-block-id={b.id} style={{ display: "grid", gap: "0.75rem", alignContent: "start" }}>
            {b.type === "text" ? (
              <>
                <Heading text={b.settings.heading} as="h3" />
                <Paragraphs text={b.settings.body} />
              </>
            ) : null}
            {b.type === "image" ? (
              <Link href={b.settings.url} ctx={ctx}>
                <Img src={b.settings.image} alt={str(b.settings.alt)} ctx={ctx} />
              </Link>
            ) : null}
            {b.type === "button" ? (
              <div className="cp-row">
                <Button label={b.settings.button_label} url={b.settings.button_url} ctx={ctx} />
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </Inner>
  );
}
