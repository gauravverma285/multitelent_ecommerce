import type { ReactNode } from "react";

import { safeHref, safeImage } from "../style";
import type { RenderContext } from "../types";

export type Settings = Record<string, unknown>;

export const str = (v: unknown): string => (typeof v === "string" ? v : "");
export const num = (v: unknown, d: number): number => (typeof v === "number" ? v : d);
export const bool = (v: unknown): boolean => v === true;
export const list = (v: unknown): Settings[] =>
  Array.isArray(v) ? v.filter((x): x is Settings => typeof x === "object" && x !== null) : [];

/** Links are inert inside the builder so clicking selects instead of navigating. */
export function Link({
  href,
  ctx,
  className,
  children,
}: {
  href: unknown;
  ctx: RenderContext;
  className?: string;
  children: ReactNode;
}) {
  const target = safeHref(href);
  const external = /^https?:\/\//i.test(target);
  return (
    <a
      href={ctx.editing ? undefined : target}
      className={className}
      {...(external && !ctx.editing ? { rel: "noopener noreferrer", target: "_blank" } : {})}
    >
      {children}
    </a>
  );
}

export function Button({ label, url, ctx, secondary = false }: { label: unknown; url: unknown; ctx: RenderContext; secondary?: boolean }) {
  if (!str(label)) return null;
  return (
    <Link href={url} ctx={ctx} className={secondary ? "cp-btn cp-btn-secondary" : "cp-btn"}>
      {str(label)}
    </Link>
  );
}

export function Img({
  src,
  alt,
  className = "cp-media",
  ctx,
  placeholder = "Image",
  frame = false,
}: {
  src: unknown;
  alt: string;
  className?: string;
  ctx: RenderContext;
  placeholder?: string;
  /**
   * Keep an empty frame on the live site when there is no image. It is only visible under the
   * artisan look (sections.css); the classic look renders nothing, as before.
   */
  frame?: boolean;
}) {
  const url = safeImage(src);
  if (!url) {
    if (ctx.editing) return <div className={`${className} cp-placeholder`}>{placeholder}</div>;
    return frame ? <div className={`${className} cp-blank`} aria-hidden /> : null;
  }
  return <img src={url} alt={alt} className={className} loading="lazy" decoding="async" />;
}

export function Heading({ text, as: Tag = "h2" }: { text: unknown; as?: "h1" | "h2" | "h3" }) {
  return str(text) ? <Tag className="cp-heading">{str(text)}</Tag> : null;
}

/** Plain text with paragraph breaks. Never HTML. */
export function Paragraphs({ text, className }: { text: unknown; className?: string }) {
  const parts = str(text).split(/\n{2,}/).filter(Boolean);
  return (
    <>
      {parts.map((p, i) => (
        <p key={i} className={className} style={{ whiteSpace: "pre-line" }}>
          {p}
        </p>
      ))}
    </>
  );
}

export interface SectionProps {
  settings: Settings;
  blocks: import("../types").Block[];
  ctx: import("../types").RenderContext;
  /** The section's id and type (catalog sections look up their data by id). */
  sectionId?: string;
  sectionType?: string;
}

export const Inner = ({ children, style }: { children: import("react").ReactNode; style?: import("react").CSSProperties }) => (
  <div className="cp-inner" style={style}>
    {children}
  </div>
);
