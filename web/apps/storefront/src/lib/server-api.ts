import "server-only";

import http from "node:http";
import https from "node:https";

import type { StoreBootstrap } from "@platform/api-client/store";

/**
 * Server-side API access for React Server Components.
 *
 * The backend resolves the tenant from the Host header, so SSR requests must
 * carry the *visitor's* host. WHATWG fetch forbids overriding Host, hence the
 * small node:http client. INTERNAL_API_URL points at the backend inside the
 * private network (e.g. http://backend:8000).
 */
const INTERNAL_API_URL = process.env.INTERNAL_API_URL ?? "http://127.0.0.1:8000";
const HOST_RE = /^[a-z0-9.-]{1,253}(:\d{1,5})?$/i;

export interface ServerResponse<T> {
  status: number;
  data: T | null;
}

export function serverGet<T>(path: string, host: string, timeoutMs = 5000): Promise<ServerResponse<T>> {
  if (!HOST_RE.test(host)) return Promise.resolve({ status: 400, data: null });
  const url = new URL(path, INTERNAL_API_URL);
  const client = url.protocol === "https:" ? https : http;
  return new Promise((resolve) => {
    const req = client.request(
      url,
      { method: "GET", headers: { host, accept: "application/json" }, timeout: timeoutMs },
      (res) => {
        const chunks: Buffer[] = [];
        res.on("data", (c: Buffer) => chunks.push(c));
        res.on("end", () => {
          const status = res.statusCode ?? 502;
          try {
            const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString("utf8")) : null;
            resolve({ status, data: status < 400 ? (body as T) : null });
          } catch {
            resolve({ status: 502, data: null });
          }
        });
      },
    );
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", () => resolve({ status: 503, data: null }));
    req.end();
  });
}

export function getBootstrap(host: string) {
  return serverGet<StoreBootstrap>("/api/v1/store/bootstrap", host);
}

export interface PublishedPage {
  slug: string;
  title: string;
  seo_title: string;
  seo_description: string;
  content: import("@platform/sections").PageContent;
  theme: Partial<import("@platform/sections").Theme>;
  version: number;
}

/** Published builder page ("home" = home page). Drafts are never served. */
export function getPage(slug: string, host: string) {
  if (!/^[a-z0-9-]{1,80}$/.test(slug)) return Promise.resolve({ status: 404, data: null });
  return serverGet<PublishedPage>(`/api/v1/store/pages/${slug}`, host);
}
