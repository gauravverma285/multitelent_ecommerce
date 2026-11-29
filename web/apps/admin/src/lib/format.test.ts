import { describe, expect, it } from "vitest";

import { formatMoney, fromLocalInput, toLocalInput } from "./format";

describe("format", () => {
  it("formats minor currency units", () => {
    expect(formatMoney(99900, "INR")).toContain("999");
    expect(formatMoney(123, "XXX-invalid")).toBe("1.23 XXX-invalid");
  });

  it("round-trips datetime-local values", () => {
    const iso = "2026-12-01T10:30:00.000Z";
    expect(fromLocalInput(toLocalInput(iso))).toBe(iso);
    expect(fromLocalInput("")).toBeNull();
    expect(toLocalInput(null)).toBe("");
  });
});
