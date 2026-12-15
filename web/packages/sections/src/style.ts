import type { CSSProperties } from "react";

import { safeColor } from "./theme";
import type { Section, Spacing } from "./types";

const JUSTIFY = { left: "flex-start", center: "center", right: "flex-end" } as const;
const SPACE: Record<Spacing, string> = { none: "0px", sm: "1rem", md: "2.5rem", lg: "4rem", xl: "6rem" };
const RADIUS = { none: "0px", sm: "0.25rem", md: "0.5rem", lg: "1rem" } as const;
const FONT = {
  theme: "var(--cp-body-font)",
  serif: "ui-serif, Georgia, serif",
  sans: "ui-sans-serif, system-ui, sans-serif",
  mono: "ui-monospace, monospace",
} as const;
export const HEADING_SIZE = { sm: "1.25rem", md: "1.75rem", lg: "2.25rem", xl: "3rem" } as const;

/** Only same-origin paths or https URLs reach CSS url(...) (backend enforces this too). */
function cssUrl(value: unknown): string | undefined {
  if (typeof value !== "string" || !value) return undefined;
  if (!(value.startsWith("/") && !value.startsWith("//")) && !value.startsWith("https://")) return undefined;
  return `url("${encodeURI(value).replace(/"/g, "%22")}")`;
}

/**
 * Section wrapper class + CSS variables. Device overrides are applied by container
 * queries in sections.css, so the builder previews and real devices match.
 */
export function sectionStyle(section: Section, editing: boolean): { className: string; style: CSSProperties } {
  const s = section.style ?? {};
  const t = section.responsive?.tablet ?? {};
  const m = section.responsive?.mobile ?? {};
  const vars: Record<string, string | number | undefined> = {
    "--pt": SPACE[s.padding_top ?? "md"],
    "--pb": SPACE[s.padding_bottom ?? "md"],
    "--al": s.align ?? "left",
    "--pt-t": t.padding_top ? SPACE[t.padding_top] : undefined,
    "--pb-t": t.padding_bottom ? SPACE[t.padding_bottom] : undefined,
    "--al-t": t.align,
    "--pt-m": m.padding_top ? SPACE[m.padding_top] : undefined,
    "--pb-m": m.padding_bottom ? SPACE[m.padding_bottom] : undefined,
    "--al-m": m.align,
    "--jc": JUSTIFY[s.align ?? "left"],
    "--jc-t": t.align ? JUSTIFY[t.align] : undefined,
    "--jc-m": m.align ? JUSTIFY[m.align] : undefined,
    "--heading-size": HEADING_SIZE[s.heading_size ?? "md"],
  };
  const style: CSSProperties = {
    ...(Object.fromEntries(Object.entries(vars).filter(([, v]) => v !== undefined)) as CSSProperties),
    backgroundColor: s.background_color ? safeColor(s.background_color, "transparent") : undefined,
    backgroundImage: cssUrl(s.background_image),
    backgroundSize: s.background_image ? "cover" : undefined,
    backgroundPosition: s.background_image ? "center" : undefined,
    color: s.text_color ? safeColor(s.text_color, "inherit") : undefined,
    borderRadius: RADIUS[s.radius ?? "none"],
    border: s.border_width ? `${s.border_width}px solid ${safeColor(s.border_color, "#e4e4e7")}` : undefined,
    fontFamily: FONT[s.font ?? "theme"],
  };
  const hide = editing ? [] : (s.hide_on ?? []).map((d) => `cp-hide-${d}`);
  const width = `cp-w-${s.width ?? "wide"}`;
  const btn = s.button_style === "outline" ? "cp-btn-outline" : "";
  return { className: ["cp-sec", width, btn, ...hide].filter(Boolean).join(" "), style };
}

/** Safe link target: relative paths and http(s) only; anything else becomes "#". */
export function safeHref(value: unknown): string {
  if (typeof value !== "string" || !value) return "#";
  if (value.startsWith("/") && !value.startsWith("//")) return value;
  if (/^https?:\/\//i.test(value)) return value;
  return "#";
}

/** A `srcset` value whose every candidate is a safe image URL with a width descriptor. */
export function safeSrcset(value: unknown): string | undefined {
  if (typeof value !== "string" || !value.trim()) return undefined;
  const parts = value.split(",").map((p) => p.trim().split(/\s+/));
  const ok = parts.every((p) => p.length === 2 && safeImage(p[0]) !== undefined && /^\d{1,5}w$/.test(p[1] ?? ""));
  return ok ? parts.map((p) => p.join(" ")).join(", ") : undefined;
}

export function safeImage(value: unknown): string | undefined {
  if (typeof value !== "string" || !value) return undefined;
  if (value.startsWith("/") && !value.startsWith("//")) return value;
  return value.startsWith("https://") ? value : undefined;
}
