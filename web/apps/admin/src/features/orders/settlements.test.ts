import { describe, expect, it } from "vitest";

import { defaultRange } from "./settlements-model";

describe("defaultRange", () => {
  it("is the seven days up to yesterday", () => {
    expect(defaultRange(new Date("2026-12-18T10:00:00Z"))).toEqual({ start: "2026-12-11", end: "2026-12-17" });
  });
  it("crosses month ends", () => {
    expect(defaultRange(new Date("2026-03-03T00:30:00Z"))).toEqual({ start: "2026-02-24", end: "2026-03-02" });
  });
});
