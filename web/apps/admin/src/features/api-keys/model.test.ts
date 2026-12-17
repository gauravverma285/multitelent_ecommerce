import { describe, expect, it } from "vitest";

import { apiBase, keyBadge, scopeSummary } from "./model";

describe("api keys model", () => {
  it("summarises scopes by area", () => {
    expect(scopeSummary(["catalog:read", "catalog:write", "orders:read"])).toBe("Catalog (read, write); Orders (read)");
    expect(scopeSummary([])).toBe("");
  });

  it("labels key status and builds the API addresses", () => {
    expect(keyBadge("revoked")).toEqual({ label: "Revoked", tone: "danger" });
    expect(apiBase("https://shop.example.com/")).toEqual({
      base: "https://shop.example.com/api/public/v1",
      docs: "https://shop.example.com/api/public/docs",
    });
  });
});
