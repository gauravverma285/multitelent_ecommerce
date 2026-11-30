import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiFetch } from "./http";

type Call = { url: string; init: RequestInit };

function jsonResponse(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("apiFetch", () => {
  let calls: Call[];

  beforeEach(() => {
    calls = [];
    vi.stubGlobal("document", { cookie: "csrf_token=abc123; other=1" });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("returns the orval response shape on success", async () => {
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      return jsonResponse(200, { ok: true });
    });
    const res = await apiFetch<{ data: unknown; status: number }>("/api/v1/store/bootstrap");
    expect(res.status).toBe(200);
    expect(res.data).toEqual({ ok: true });
    expect(calls[0]!.init.credentials).toBe("same-origin");
  });

  it("adds the CSRF header on unsafe methods only", async () => {
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      return jsonResponse(204);
    });
    await apiFetch("/api/v1/admin/auth/logout-all", { method: "POST" });
    await apiFetch("/api/v1/admin/auth/me");
    expect(new Headers(calls[0]!.init.headers).get("X-CSRF-Token")).toBe("abc123");
    expect(new Headers(calls[1]!.init.headers).get("X-CSRF-Token")).toBeNull();
  });

  it("lets the browser set the multipart boundary for uploads", async () => {
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      return jsonResponse(201, {});
    });
    const form = new FormData();
    form.append("file", new Blob(["x"]), "x.png");
    await apiFetch("/api/v1/admin/builder/media", {
      method: "POST",
      body: form,
      headers: { "Content-Type": "multipart/form-data" },
    });
    const headers = new Headers(calls[0]!.init.headers);
    expect(headers.get("Content-Type")).toBeNull();
    expect(headers.get("X-CSRF-Token")).toBe("abc123");
  });

  it("refreshes once for concurrent 401s and retries", async () => {
    let refreshed = false;
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      if (url.endsWith("/auth/refresh")) {
        refreshed = true;
        return jsonResponse(200, {});
      }
      return refreshed ? jsonResponse(200, { me: 1 }) : jsonResponse(401, { code: "token_expired" });
    });
    const results = await Promise.all([
      apiFetch<{ data: unknown }>("/api/v1/admin/staff"),
      apiFetch<{ data: unknown }>("/api/v1/admin/roles"),
    ]);
    expect(results.map((r) => r.data)).toEqual([{ me: 1 }, { me: 1 }]);
    expect(calls.filter((c) => c.url.endsWith("/auth/refresh"))).toHaveLength(1);
  });

  it("never refreshes for auth endpoints and throws ApiError with the envelope", async () => {
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      return jsonResponse(401, {
        code: "invalid_credentials",
        detail: "Invalid email or password.",
        fields: {},
        request_id: "rid-1",
      });
    });
    const err = await apiFetch("/api/v1/store/auth/login", { method: "POST", body: "{}" }).catch(
      (e: unknown) => e,
    );
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("invalid_credentials");
    expect((err as ApiError).requestId).toBe("rid-1");
    expect(calls).toHaveLength(1);
  });
});
