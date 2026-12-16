import { FONTS, type Theme, fontStylesheetUrl, themeVars } from "@platform/sections";

/** Tenant branding -> CSS custom properties. Only well-formed hex colours are accepted. */
const HEX = /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i;

export function safeColor(value: unknown, fallback: string): string {
  return typeof value === "string" && HEX.test(value) ? value : fallback;
}

/** Pick black or white text for a background colour (WCAG relative luminance). */
export function contrastText(hex: string): "#000000" | "#ffffff" {
  const full =
    hex.length === 4
      ? hex
          .slice(1)
          .split("")
          .map((c) => c + c)
          .join("")
      : hex.slice(1);
  const [r, g, b] = [0, 2, 4].map((i) => {
    const c = parseInt(full.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return luminance > 0.179 ? "#000000" : "#ffffff";
}

interface Branding {
  primary_color?: unknown;
  secondary_color?: unknown;
  background_color?: unknown;
  text_color?: unknown;
  heading_font?: unknown;
  body_font?: unknown;
  look?: unknown;
}

/** The section theme the branding describes (only the fields that style whole pages). */
function brandingTheme(branding: Branding): Partial<Theme> {
  const font = (v: unknown) => (typeof v === "string" && v in FONTS ? v : "inter");
  return {
    primary: safeColor(branding.primary_color, "#111827"),
    secondary: safeColor(branding.secondary_color, "#f59e0b"),
    background: safeColor(branding.background_color, "#ffffff"),
    text: safeColor(branding.text_color, "#0a0a0a"),
    heading_font: font(branding.heading_font),
    body_font: font(branding.body_font),
    look: branding.look === "artisan" ? "artisan" : "classic",
  };
}

/**
 * Template 9: under the artisan look, shop, product, cart and account pages take the theme's
 * background, text colour and fonts too. The classic look leaves those pages as they were.
 */
export function lookOf(branding: Branding): { name: "classic" | "artisan"; fonts: string | null } {
  const theme = brandingTheme(branding);
  return theme.look === "artisan"
    ? { name: "artisan", fonts: fontStylesheetUrl(theme) }
    : { name: "classic", fonts: null };
}

export function brandStyle(branding: Branding) {
  const brand = safeColor(branding.primary_color, "#111827");
  const accent = safeColor(branding.secondary_color, "#f59e0b");
  const base = {
    "--brand": brand,
    "--brand-foreground": contrastText(brand),
    "--accent": accent,
  } as Record<string, string>;
  if (branding.look !== "artisan") return base;
  return { ...(themeVars(brandingTheme(branding)) as Record<string, string>), ...base };
}
