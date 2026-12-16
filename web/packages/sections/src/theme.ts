import type { CSSProperties } from "react";

import type { Theme } from "./types";

const HEX = /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i;

/** Fonts are an allowlist (the backend rejects anything else). */
export const FONTS: Record<string, { family: string; google?: string }> = {
  system: { family: "ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif" },
  inter: { family: "Inter, ui-sans-serif, system-ui, sans-serif", google: "Inter:wght@400;600;700" },
  roboto: { family: "Roboto, ui-sans-serif, system-ui, sans-serif", google: "Roboto:wght@400;500;700" },
  poppins: { family: "Poppins, ui-sans-serif, system-ui, sans-serif", google: "Poppins:wght@400;600;700" },
  montserrat: { family: "Montserrat, ui-sans-serif, system-ui, sans-serif", google: "Montserrat:wght@400;600;700" },
  lora: { family: "Lora, ui-serif, Georgia, serif", google: "Lora:wght@400;600;700" },
  playfair: { family: "'Playfair Display', ui-serif, Georgia, serif", google: "Playfair+Display:wght@400;600;700" },
  nunito_sans: { family: "'Nunito Sans', ui-sans-serif, system-ui, sans-serif", google: "Nunito+Sans:wght@400;600;700" },
};

/** Theme looks (Template 9). "classic" is how every section rendered before looks existed. */
export type Look = "classic" | "artisan";
export function themeLook(theme: Partial<Theme> | undefined): Look {
  return theme?.look === "artisan" ? "artisan" : "classic";
}

export const DEFAULT_THEME: Theme = {
  primary: "#111827",
  secondary: "#f59e0b",
  background: "#ffffff",
  text: "#0a0a0a",
  heading_font: "inter",
  body_font: "inter",
  radius: "md",
  button_style: "solid",
};

export function safeColor(value: unknown, fallback: string): string {
  return typeof value === "string" && HEX.test(value) ? value : fallback;
}

/** Black or white, whichever reads better on ``hex`` (WCAG relative luminance). */
export function contrastText(hex: string): "#000000" | "#ffffff" {
  const full = hex.length === 4 ? [...hex.slice(1)].map((c) => c + c).join("") : hex.slice(1);
  const [r, g, b] = [0, 2, 4].map((i) => {
    const c = parseInt(full.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 ? "#000000" : "#ffffff";
}

const RADIUS = { none: "0px", sm: "0.25rem", md: "0.5rem", lg: "1rem" } as const;

/** CSS variables consumed by sections.css and the components. */
export function themeVars(theme: Partial<Theme> | undefined): CSSProperties {
  const t = { ...DEFAULT_THEME, ...(theme ?? {}) };
  const primary = safeColor(t.primary, DEFAULT_THEME.primary);
  const accent = safeColor(t.secondary, DEFAULT_THEME.secondary);
  return {
    "--cp-primary": primary,
    "--cp-primary-fg": contrastText(primary),
    "--cp-accent": accent,
    "--cp-accent-fg": contrastText(accent),
    "--cp-bg": safeColor(t.background, DEFAULT_THEME.background),
    "--cp-fg": safeColor(t.text, DEFAULT_THEME.text),
    "--cp-radius": RADIUS[t.radius] ?? RADIUS.md,
    "--cp-btn-radius": t.button_style === "pill" ? "999px" : (RADIUS[t.radius] ?? RADIUS.md),
    "--cp-heading-font": (FONTS[t.heading_font] ?? FONTS.inter!).family,
    "--cp-body-font": (FONTS[t.body_font] ?? FONTS.inter!).family,
  } as CSSProperties;
}

/** Google Fonts stylesheet URL for the theme's fonts, or null for system fonts only. */
export function fontStylesheetUrl(theme: Partial<Theme> | undefined): string | null {
  const t = { ...DEFAULT_THEME, ...(theme ?? {}) };
  const families = [...new Set([t.heading_font, t.body_font])]
    .map((f) => FONTS[f]?.google)
    .filter((f): f is string => Boolean(f));
  if (!families.length) return null;
  return `https://fonts.googleapis.com/css2?${families.map((f) => `family=${f}`).join("&")}&display=swap`;
}
