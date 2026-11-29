import { describe, expect, it } from "vitest";

import { changePasswordSchema, loginSchema } from "./schemas";

describe("auth schemas", () => {
  it("validates login input", () => {
    expect(loginSchema.safeParse({ email: "a@b.co", password: "x" }).success).toBe(true);
    expect(loginSchema.safeParse({ email: "nope", password: "" }).success).toBe(false);
  });

  it("enforces the password policy and confirmation", () => {
    const base = { current_password: "old" };
    expect(
      changePasswordSchema.safeParse({
        ...base,
        new_password: "1234567890",
        confirm_password: "1234567890",
      }).success,
    ).toBe(false);
    expect(
      changePasswordSchema.safeParse({
        ...base,
        new_password: "Long-enough-pass",
        confirm_password: "different-pass",
      }).success,
    ).toBe(false);
    expect(
      changePasswordSchema.safeParse({
        ...base,
        new_password: "Long-enough-pass",
        confirm_password: "Long-enough-pass",
      }).success,
    ).toBe(true);
  });
});
