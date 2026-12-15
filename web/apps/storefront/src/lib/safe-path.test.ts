import { safeLocalPath } from "@platform/ui";
import { describe, expect, it } from "vitest";

describe("safeLocalPath", () => {
  it("keeps plain same-site paths", () => {
    expect(safeLocalPath("/account/orders?page=2", "/x")).toBe("/account/orders?page=2");
    expect(safeLocalPath("/", "/x")).toBe("/");
  });

  it("refuses anything that leaves the site", () => {
    for (const raw of [
      null,
      "",
      "https://evil.example",
      "//evil.example",
      "/\\evil.example",
      "/\\/evil.example",
      "\\\\evil.example",
      "/\t/evil.example",
      "/\n/evil.example",
      "javascript:alert(1)",
      "account",
    ]) {
      expect(safeLocalPath(raw, "/fallback")).toBe("/fallback");
    }
  });
});
