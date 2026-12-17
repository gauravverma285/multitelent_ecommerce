import type * as adminApi from "@platform/api-client/admin";

/** Add or remove one event type, keeping the server's order. */
export function toggleEvent(all: string[], selected: string[], type: string): string[] {
  const set = new Set(selected);
  if (set.has(type)) set.delete(type);
  else set.add(type);
  return all.filter((t) => set.has(t));
}

export function deliveryBadge(d: Pick<adminApi.WebhookDelivery, "status" | "attempts">): {
  label: string;
  tone: "success" | "warning" | "danger";
} {
  if (d.status === "succeeded") return { label: "Delivered", tone: "success" };
  if (d.status === "gave_up") return { label: "Gave up", tone: "danger" };
  return { label: d.attempts ? `Retrying (attempt ${d.attempts} failed)` : "Pending", tone: "warning" };
}

export function resultText(d: Pick<adminApi.WebhookDelivery, "response_status" | "error">): string {
  if (d.response_status && d.response_status >= 200 && d.response_status < 300) return `HTTP ${d.response_status}`;
  if (d.response_status) return `HTTP ${d.response_status}${d.error ? `: ${d.error}` : ""}`;
  return d.error || "Not sent yet";
}

export const VERIFY_NODE = `import crypto from "node:crypto";

// rawBody: the request body exactly as received (a Buffer), before JSON parsing.
export function verify(rawBody, header, secret) {
  const parts = Object.fromEntries(header.split(",").map((p) => p.split("=")));
  const age = Math.abs(Date.now() / 1000 - Number(parts.t));
  if (!parts.t || !parts.v1 || age > 300) return false;
  const mac = crypto.createHmac("sha256", secret).update(\`\${parts.t}.\`).update(rawBody).digest("hex");
  return crypto.timingSafeEqual(Buffer.from(mac), Buffer.from(parts.v1));
}`;

export const VERIFY_PYTHON = `import hashlib, hmac, time

def verify(raw_body: bytes, header: str, secret: str) -> bool:
    parts = dict(p.split("=", 1) for p in header.split(","))
    if abs(time.time() - int(parts.get("t", 0))) > 300:
        return False
    mac = hmac.new(secret.encode(), f"{parts['t']}.".encode() + raw_body, hashlib.sha256)
    return hmac.compare_digest(mac.hexdigest(), parts.get("v1", ""))`;
