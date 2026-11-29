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

export function brandStyle(branding: { primary_color?: unknown; secondary_color?: unknown }) {
  const brand = safeColor(branding.primary_color, "#111827");
  const accent = safeColor(branding.secondary_color, "#f59e0b");
  return {
    "--brand": brand,
    "--brand-foreground": contrastText(brand),
    "--accent": accent,
  } as Record<string, string>;
}
