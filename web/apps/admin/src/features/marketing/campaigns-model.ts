/** Pure helpers for Marketing → Campaigns (unit tested). The server validates, renders and
 * sends; these only build blocks, read errors and decide which buttons to show. */

export type BlockType = "heading" | "text" | "image" | "button" | "products" | "coupon";

export type Block = {
  type: BlockType;
  text?: string;
  media_id?: string;
  alt?: string;
  link?: string;
  label?: string;
  url?: string;
  product_ids?: string[];
  code?: string;
};

export type Status = "draft" | "scheduled" | "sending" | "paused" | "sent" | "cancelled";
export type Action = "unschedule" | "pause" | "resume" | "cancel";

export const MAX_BLOCKS = 30;
export const MAX_PRODUCTS = 8;

export const BLOCK_LABELS: Record<BlockType, string> = {
  heading: "Heading",
  text: "Text",
  image: "Image",
  button: "Button",
  products: "Products",
  coupon: "Coupon code",
};

/** A new block of a type, with starting values the server accepts once filled in. */
export function newBlock(type: BlockType): Block {
  switch (type) {
    case "heading": return { type, text: "" };
    case "text": return { type, text: "" };
    case "image": return { type, media_id: "", alt: "", link: "" };
    case "button": return { type, label: "Shop now", url: "/" };
    case "products": return { type, product_ids: [] };
    case "coupon": return { type, code: "", text: "Use this code at checkout" };
  }
}

/** Only the fields a block type uses: what the editor sends to the server. */
export function cleanBlock(b: Block): Block {
  switch (b.type) {
    case "heading":
    case "text": return { type: b.type, text: b.text ?? "" };
    case "image": {
      const out: Block = { type: b.type, media_id: b.media_id ?? "" };
      if (b.alt?.trim()) out.alt = b.alt.trim();
      if (b.link?.trim()) out.link = b.link.trim();
      return out;
    }
    case "button": return { type: b.type, label: b.label ?? "", url: (b.url ?? "").trim() };
    case "products": return { type: b.type, product_ids: b.product_ids ?? [] };
    case "coupon": {
      const out: Block = { type: b.type, code: (b.code ?? "").trim() };
      if (b.text?.trim()) out.text = b.text.trim();
      return out;
    }
  }
}

/** Moves block i up (-1) or down (+1); out-of-range moves change nothing. */
export function moveBlock<T>(list: readonly T[], i: number, dir: -1 | 1): T[] {
  const j = i + dir;
  if (i < 0 || i >= list.length || j < 0 || j >= list.length) return [...list];
  const out = [...list];
  [out[i], out[j]] = [out[j] as T, out[i] as T];
  return out;
}

/** The server's errors for block i, keyed by field ("" = the block itself). */
export function blockErrors(fields: Record<string, string>, i: number): Record<string, string> {
  const out: Record<string, string> = {};
  const prefix = `blocks.${i}`;
  for (const [k, v] of Object.entries(fields)) {
    if (k === prefix) out[""] = v;
    else if (k.startsWith(`${prefix}.`)) out[k.slice(prefix.length + 1)] = v;
  }
  return out;
}

export function statusTone(s: Status): "neutral" | "success" | "warning" | "danger" | "info" {
  switch (s) {
    case "draft": return "neutral";
    case "scheduled": return "info";
    case "sending": return "info";
    case "paused": return "warning";
    case "sent": return "success";
    case "cancelled": return "danger";
  }
}

/** The status changes allowed from a status (scheduling a draft is separate). */
export function actionsFor(s: Status): Action[] {
  switch (s) {
    case "scheduled": return ["unschedule", "cancel"];
    case "sending": return ["pause", "cancel"];
    case "paused": return ["resume", "cancel"];
    default: return [];
  }
}

export const ACTION_LABELS: Record<Action, string> = {
  unschedule: "Back to draft",
  pause: "Pause",
  resume: "Resume",
  cancel: "Cancel campaign",
};

/** "12.5%" of a whole, or "—" when nothing was sent. */
export function rate(part: number, whole: number): string {
  if (!whole) return "—";
  const r = (part / whole) * 100;
  return `${r >= 10 || r === 0 ? Math.round(r) : r.toFixed(1)}%`;
}

/** A local date-time input value ("2026-12-20T09:30") as an ISO time, or null when empty. */
export function localToIso(value: string): string | null {
  if (!value) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

// --- WhatsApp campaigns -------------------------------------------------------------------------

export type WaParam = "customer_name" | "store_name" | "coupon_code" | "store_link";

/** How many distinct {{n}} placeholders a template body has (as Meta counts them). */
export function placeholderCount(body: string): number {
  return new Set([...body.matchAll(/\{\{\s*(\d+)\s*\}\}/g)].map((m) => m[1])).size;
}

/** The body with each {{n}} replaced by the n-th value (kept as {{n}} when there is none). */
export function fillTemplate(body: string, values: readonly string[]): string {
  return body.replace(/\{\{\s*(\d+)\s*\}\}/g, (all, n: string) => values[Number(n) - 1] || all);
}

/** One value per placeholder: keeps the choices made so far, adds a sensible next one. */
export function resizeParams(current: readonly WaParam[], count: number): WaParam[] {
  const order: WaParam[] = ["customer_name", "store_name", "coupon_code", "store_link"];
  const out = current.slice(0, count);
  while (out.length < count) out.push(order[out.length % order.length] as WaParam);
  return out;
}

/** What each value looks like in the preview. */
export function sampleValue(p: WaParam, store: string, coupon: string): string {
  switch (p) {
    case "customer_name": return "Priya";
    case "store_name": return store || "Your store";
    case "coupon_code": return coupon || "CODE";
    case "store_link": return "https://your-store";
  }
}
