import type { CSSProperties, ReactNode } from "react";

import { safeHref } from "../style";
import { safeColor } from "../theme";
import type { Block, RenderContext } from "../types";
import {
  Button,
  Heading,
  Img,
  Inner,
  Link,
  Paragraphs,
  type SectionProps,
  type Settings,
  bool,
  list,
  num,
  str,
} from "./util";

export type { SectionProps } from "./util";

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

/** Line icons for the header (decorative; every link also has an accessible name). */
const ICON_PATHS: Record<"search" | "heart" | "bag" | "user" | "menu", string> = {
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14Zm9 16-4.35-4.35",
  heart: "M12 20s-7-4.35-7-10a4 4 0 0 1 7-2.65A4 4 0 0 1 19 10c0 5.65-7 10-7 10Z",
  bag: "M6 8h12l-1 12H7L6 8Zm3 0V6a3 3 0 0 1 6 0v2",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 8a7 7 0 0 1 14 0",
  menu: "M4 7h16M4 12h16M4 17h16",
};

function Icon({ name }: { name: keyof typeof ICON_PATHS }) {
  return (
    <svg className="cp-icon" viewBox="0 0 24 24" width="22" height="22" aria-hidden focusable="false">
      <path d={ICON_PATHS[name]} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function Header({ settings: s, ctx }: SectionProps) {
  const icons = str(s.link_style) === "icons";
  const drawer = str(s.mobile_menu) === "drawer";
  const links = [
    bool(s.show_search) ? { key: "search", href: "/search", label: "Search", icon: "search" as const } : null,
    bool(s.show_wishlist) ? { key: "wishlist", href: "/wishlist", label: "Wishlist", icon: "heart" as const } : null,
    bool(s.show_account) ? { key: "account", href: "/account", label: "Account", icon: "user" as const } : null,
    bool(s.show_cart) ? { key: "cart", href: "/cart", label: "Cart", icon: "bag" as const } : null,
  ].filter((l) => l !== null);
  const menu = list(s.menu).map((item, i) => (
    <Link key={i} href={item.url} ctx={ctx}>
      {str(item.label)}
    </Link>
  ));
  return (
    <Inner>
      <div className={`cp-header ${bool(s.sticky) && !ctx.editing ? "cp-sticky" : ""} ${drawer ? "cp-header-drawer" : ""}`}>
        {drawer ? (
          <details className="cp-drawer">
            <summary aria-label="Menu">
              <Icon name="menu" />
            </summary>
            <nav aria-label="Main (phone)" className="cp-drawer-panel">
              {menu}
            </nav>
          </details>
        ) : null}
        <Link href="/" ctx={ctx}>
          <span style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
            <Img src={s.logo} alt={ctx.storeName} className="cp-logo" ctx={{ ...ctx, editing: false }} />
            {bool(s.show_store_name) ? <strong className="cp-store-name">{ctx.storeName}</strong> : null}
          </span>
        </Link>
        <nav aria-label="Main" className="cp-header-menu">
          {menu}
        </nav>
        <nav aria-label="Account" className={icons ? "cp-header-icons" : undefined}>
          {links.map((l) => (
            <Link key={l.key} href={l.href} ctx={ctx}>
              {icons ? (
                <span className="cp-icon-link" aria-label={l.label} title={l.label}>
                  <Icon name={l.icon} />
                  {l.key === "cart" && ctx.cartCount ? <span className="cp-count">{ctx.cartCount}</span> : null}
                </span>
              ) : (
                <>
                  {l.label}
                  {l.key === "cart" && ctx.cartCount ? <span className="cp-count-inline">{ctx.cartCount}</span> : null}
                </>
              )}
            </Link>
          ))}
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
  const buttons = (
    <div className="cp-row">
      <Button label={s.button_label} url={s.button_url} ctx={ctx} />
      <Button label={s.button2_label} url={s.button2_url} ctx={ctx} secondary />
    </div>
  );
  const eyebrow = str(s.eyebrow) ? <p className="cp-eyebrow">{str(s.eyebrow)}</p> : null;
  if (str(s.layout) === "split") {
    // Text beside a framed image; with no image the frame stays (blank) under the artisan look.
    return (
      <div className="cp-hero-split" style={{ "--hero-h": height } as CSSProperties}>
        <div className="cp-hero-split-body">
          {eyebrow}
          <Heading text={s.heading} as="h1" />
          <Paragraphs text={s.subheading} className="cp-muted" />
          {buttons}
        </div>
        <Img src={image} alt="" className="cp-media cp-hero-split-media" ctx={ctx} placeholder="Hero image" frame />
      </div>
    );
  }
  // "dark": dark text over a white veil (light artwork); default "light": white text, dark veil.
  const dark = str(s.text_style) === "dark";
  return (
    <div className="cp-hero" style={{ "--hero-h": height } as CSSProperties}>
      {image ? (
        <>
          <Img src={image} alt="" className="" ctx={ctx} />
          <div className={`cp-hero-overlay ${dark ? "cp-overlay-light" : ""}`} style={{ opacity: num(s.overlay, 30) / 100 }} />
        </>
      ) : null}
      <div className={`cp-hero-body ${image ? (dark ? "cp-on-light-image" : "cp-on-image") : ""}`}>
        {eyebrow}
        <Heading text={s.heading} as="h1" />
        <Paragraphs text={s.subheading} className="cp-muted" />
        {buttons}
      </div>
    </div>
  );
}

export function PromotionalBanner({ settings: s, ctx }: SectionProps) {
  return (
    <Inner>
      <div className={`cp-promo ${str(s.layout) === "right" ? "cp-image-right" : ""}`}>
        <Img src={s.image} alt="" ctx={ctx} placeholder="Promotion image" frame />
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
        {ctx.policies?.length ? (
          <nav aria-label="Store policies" className="cp-row cp-footer-policies">
            {ctx.policies.map((p) => (
              <Link key={p.kind} href={`/policies/${p.kind}`} ctx={ctx}>
                {p.title}
              </Link>
            ))}
          </nav>
        ) : null}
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
                <Img src={b.settings.image} alt={str(b.settings.alt)} ctx={ctx} frame />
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

/** Template 9: tiles of different sizes (small, wide, tall, large) with an image and a link. */
export function BentoGrid({ settings: s, blocks, ctx }: SectionProps) {
  const tiles = blocks.filter((b) => b.type === "tile");
  return (
    <Inner>
      {str(s.eyebrow) ? <p className="cp-eyebrow">{str(s.eyebrow)}</p> : null}
      <Heading text={s.heading} />
      <Paragraphs text={s.text} className="cp-muted" />
      <div className="cp-bento">
        {tiles.length === 0 && ctx.editing ? (
          <div className="cp-placeholder cp-muted" style={{ padding: "2rem" }}>
            Add tiles
          </div>
        ) : null}
        {tiles.map((b) => {
          const t = b.settings;
          const size = ["small", "wide", "tall", "large"].includes(str(t.size)) ? str(t.size) : "small";
          const style: CSSProperties = {
            backgroundColor: t.background_color ? safeColor(t.background_color, "transparent") : undefined,
            color: t.text_color ? safeColor(t.text_color, "inherit") : undefined,
          };
          const body = (
            <>
              <Img src={t.image} alt="" className="cp-bento-media" ctx={ctx} placeholder="Tile image" frame />
              <div className="cp-bento-body">
                <Heading text={t.heading} as="h3" />
                <Paragraphs text={t.text} className="cp-muted" />
                {str(t.label) ? <span className="cp-bento-link">{str(t.label)} →</span> : null}
              </div>
            </>
          );
          return str(t.url) && !ctx.editing ? (
            <a key={b.id} data-block-id={b.id} className={`cp-bento-tile cp-bento-${size}`} style={style} href={safeHref(t.url)}>
              {body}
            </a>
          ) : (
            <div key={b.id} data-block-id={b.id} className={`cp-bento-tile cp-bento-${size}`} style={style}>
              {body}
            </div>
          );
        })}
      </div>
    </Inner>
  );
}
