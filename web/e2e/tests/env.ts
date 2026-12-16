import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const storeTemplate = process.env.E2E_STORE_ORIGIN_TEMPLATE ?? "http://{slug}.localhost:3000";
const adminTemplate = process.env.E2E_ADMIN_ORIGIN_TEMPLATE ?? "http://{slug}.localhost:3001";

export const PASSWORD = process.env.E2E_PASSWORD ?? "Dev-Pass-2026!";
export const PLATFORM_ADMIN = "admin@platform.test";

export const storeUrl = (slug: string, path = "/") => `${storeTemplate.replace("{slug}", slug)}${path}`;
export const adminUrl = (slug: string, path = "") =>
  `${adminTemplate.replace("{slug}", slug)}/admin${path}`;
export const consoleUrl = (path = "") => adminUrl("console", path);

/** Unique per run so the suite can be re-run against the same database. */
export const uniqueEmail = (prefix: string) =>
  `${prefix}+${Date.now()}${Math.floor(Math.random() * 1000)}@example.com`;

const TOKEN_LINK = /https?:\/\/\S+token=[A-Za-z0-9_-]+/;

/** Mailpit (docker compose): newest message to `recipient`, via its REST API. */
async function linkFromMailpit(baseUrl: string, recipient: string, pattern: RegExp): Promise<string | null> {
  const search = await fetch(
    `${baseUrl}/api/v1/search?query=${encodeURIComponent(`to:"${recipient}"`)}&limit=1`,
  );
  if (!search.ok) return null;
  const { messages } = (await search.json()) as { messages?: { ID: string }[] };
  const id = messages?.[0]?.ID;
  if (!id) return null;
  const message = await fetch(`${baseUrl}/api/v1/message/${id}`);
  if (!message.ok) return null;
  const { Text } = (await message.json()) as { Text?: string };
  return Text?.match(pattern)?.[0] ?? null;
}

/**
 * Returns the first token link in the newest email to `recipient`, read from
 * Mailpit (E2E_MAILPIT_URL, Docker) or Django's file backend (E2E_MAIL_DIR).
 */
export async function latestLinkFor(recipient: string, timeoutMs = 15_000, pattern: RegExp = TOKEN_LINK): Promise<string> {
  const mailpit = process.env.E2E_MAILPIT_URL;
  const dir = process.env.E2E_MAIL_DIR;
  if (!mailpit && !dir) {
    throw new Error("Set E2E_MAILPIT_URL (Docker) or E2E_MAIL_DIR (file email backend).");
  }
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (mailpit) {
      const link = await linkFromMailpit(mailpit, recipient, pattern).catch(() => null);
      if (link) return link;
      await new Promise((r) => setTimeout(r, 250));
      continue;
    }
    if (!dir) break;
    const files = readdirSync(dir)
      .map((name) => join(dir, name))
      .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs);
    for (const file of files) {
      const body = readFileSync(file, "utf8");
      if (body.includes(`To: ${recipient}`)) {
        const match = body.match(pattern);
        if (match) return match[0];
      }
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`No email with a link was delivered to ${recipient}.`);
}

/**
 * GET a public store API path through the browser (Chromium resolves *.localhost itself;
 * Node's resolver used by `page.request` may not). Returns status and parsed JSON.
 */
export async function storeApi(
  context: import("@playwright/test").BrowserContext,
  slug: string,
  path: string,
): Promise<{ status: number; body: any }> {
  const tab = await context.newPage();
  try {
    const res = await tab.goto(storeUrl(slug, path));
    const text = await tab.locator("body").innerText();
    let body: unknown = null;
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
    return { status: res?.status() ?? 0, body };
  } finally {
    await tab.close();
  }
}
