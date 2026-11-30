/**
 * Browser HTTP layer used by every generated API hook.
 *
 * - Same-origin requests (`/api/...`), so the HttpOnly auth cookies are sent.
 * - Adds the double-submit CSRF header on unsafe methods.
 * - On 401 (expired/revoked access token) performs ONE refresh for all
 *   concurrent requests (single flight), then retries once.
 * - Non-2xx responses throw ApiError carrying the backend's error envelope.
 */

export interface ApiErrorBody {
  type?: string;
  code?: string;
  detail?: string;
  fields?: Record<string, string[]>;
  request_id?: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly fields: Record<string, string[]>;
  readonly requestId: string | undefined;

  constructor(status: number, body: ApiErrorBody | undefined) {
    super(body?.detail ?? `Request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.code = body?.code ?? "error";
    this.fields = body?.fields ?? {};
    this.requestId = body?.request_id;
  }
}

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const NAMESPACE_RE = /^\/api\/v1\/(platform|admin|store|seller)\//;
const REFRESHABLE_CODES = new Set(["token_expired", "token_revoked", "not_authenticated"]);

let baseUrl = "";
const inflightRefresh = new Map<string, Promise<boolean>>();

/** Override the API origin (tests, or non-proxied development). Defaults to same-origin. */
export function configureApi(options: { baseUrl?: string }): void {
  baseUrl = options.baseUrl ?? "";
}

export function readCookie(name: string): string | undefined {
  if (typeof document === "undefined") return undefined;
  const match = document.cookie.split("; ").find((part) => part.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : undefined;
}

function withDefaults(init: RequestInit = {}): RequestInit {
  const headers = new Headers(init.headers);
  const method = (init.method ?? "GET").toUpperCase();
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  // Multipart uploads: the browser must set the boundary itself.
  const isForm = typeof FormData !== "undefined" && init.body instanceof FormData;
  if (isForm) headers.delete("Content-Type");
  else if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (UNSAFE.has(method)) {
    const csrf = readCookie("csrf_token");
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  return { ...init, method, headers, credentials: "same-origin" };
}

function refreshUrlFor(url: string): string | null {
  const path = url.replace(/^https?:\/\/[^/]+/, "");
  const match = NAMESPACE_RE.exec(path);
  if (!match || path.includes("/auth/")) return null; // never refresh auth endpoints
  return `/api/v1/${match[1]}/auth/refresh`;
}

async function refreshOnce(refreshUrl: string): Promise<boolean> {
  let pending = inflightRefresh.get(refreshUrl);
  if (!pending) {
    pending = fetch(`${baseUrl}${refreshUrl}`, withDefaults({ method: "POST", body: "{}" }))
      .then((res) => res.ok)
      .catch(() => false)
      .finally(() => inflightRefresh.delete(refreshUrl));
    inflightRefresh.set(refreshUrl, pending);
  }
  return pending;
}

async function parseBody(res: Response): Promise<unknown> {
  if (res.status === 204 || res.status === 202) return undefined;
  const text = await res.text();
  if (!text) return undefined;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/**
 * Orval mutator. Returns `{ data, status, headers }` (Orval fetch-client shape).
 */
export async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  let res = await fetch(`${baseUrl}${url}`, withDefaults(init));

  if (res.status === 401) {
    const refreshUrl = refreshUrlFor(url);
    const body = (await res.clone().json().catch(() => undefined)) as ApiErrorBody | undefined;
    if (refreshUrl && REFRESHABLE_CODES.has(body?.code ?? "not_authenticated")) {
      if (await refreshOnce(refreshUrl)) {
        res = await fetch(`${baseUrl}${url}`, withDefaults(init));
      }
    }
  }

  const data = await parseBody(res);
  if (!res.ok) {
    throw new ApiError(res.status, (data ?? undefined) as ApiErrorBody | undefined);
  }
  return { data, status: res.status, headers: res.headers } as T;
}

export default apiFetch;

/** Picked up by Orval: every generated hook's error type is ApiError. */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export type ErrorType<_Error> = ApiError;
