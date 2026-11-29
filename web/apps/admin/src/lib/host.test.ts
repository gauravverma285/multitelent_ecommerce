import { describe, expect, it } from "vitest";

import { normalizeHost, rewritePath, surfaceForHost } from "./host";

describe("host routing", () => {
  it("normalizes host headers", () => {
    expect(normalizeHost("Console.Localhost:3001")).toBe("console.localhost");
    expect(normalizeHost("shop.example.com.")).toBe("shop.example.com");
    expect(normalizeHost(undefined)).toBe("");
  });

  it("classifies console vs tenant hosts", () => {
    const hosts = ["console.localhost"];
    expect(surfaceForHost("console.localhost:3001", hosts)).toBe("console");
    expect(surfaceForHost("demo.localhost", hosts)).toBe("tenant");
    expect(surfaceForHost("shop.custom-domain.com", hosts)).toBe("tenant");
  });

  it("rewrites public paths into the right surface", () => {
    expect(rewritePath("console", "/")).toBe("/console");
    expect(rewritePath("tenant", "/login")).toBe("/tenant/login");
  });

  it("blocks direct access to internal segments", () => {
    expect(rewritePath("tenant", "/console")).toBeNull();
    expect(rewritePath("tenant", "/console/login")).toBeNull();
    expect(rewritePath("console", "/tenant/account")).toBeNull();
  });
});
