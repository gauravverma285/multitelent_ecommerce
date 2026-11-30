/** Variant selection for the product page: pure functions, unit tested. */
export interface VariantLike {
  id: string;
  options: Record<string, string>;
  availability: "in_stock" | "low_stock" | "out_of_stock";
  is_default: boolean;
}

export type Selection = Record<string, string>;

export function initialSelection(variants: readonly VariantLike[], codes: readonly string[]): Selection {
  const start = variants.find((v) => v.is_default && v.availability !== "out_of_stock")
    ?? variants.find((v) => v.availability !== "out_of_stock")
    ?? variants.find((v) => v.is_default)
    ?? variants[0];
  return Object.fromEntries(codes.map((c) => [c, start?.options[c] ?? ""]));
}

export function matchVariant<V extends VariantLike>(variants: readonly V[], codes: readonly string[], sel: Selection): V | undefined {
  return variants.find((v) => codes.every((c) => v.options[c] === sel[c]));
}

/**
 * State of one option given the other current choices:
 * "available" (a sellable variant exists), "sold_out" (exists but out of stock),
 * "unavailable" (no such combination).
 */
export function optionState(
  variants: readonly VariantLike[], codes: readonly string[], sel: Selection, code: string, value: string,
): "available" | "sold_out" | "unavailable" {
  const candidate = { ...sel, [code]: value };
  const v = matchVariant(variants, codes, candidate);
  if (v) return v.availability === "out_of_stock" ? "sold_out" : "available";
  return "unavailable";
}

/** Choosing an option that forms no variant with the others: keep it, adjust the rest. */
export function choose(variants: readonly VariantLike[], codes: readonly string[], sel: Selection, code: string, value: string): Selection {
  const next = { ...sel, [code]: value };
  if (matchVariant(variants, codes, next)) return next;
  const fallback = variants.find((v) => v.options[code] === value && v.availability !== "out_of_stock")
    ?? variants.find((v) => v.options[code] === value);
  return fallback ? Object.fromEntries(codes.map((c) => [c, fallback.options[c] ?? ""])) : next;
}
