import { z } from "zod";

const email = z.email("Enter a valid email address.").max(254);
/** Mirrors the backend password policy (min length 10, not all digits). */
export const password = z
  .string()
  .min(10, "Use at least 10 characters.")
  .max(256)
  .refine((v) => !/^\d+$/.test(v), "Password cannot be entirely numeric.");

export const loginSchema = z.object({ email, password: z.string().min(1, "Enter your password.") });
export type LoginValues = z.infer<typeof loginSchema>;

export const registerSchema = z.object({
  first_name: z.string().max(100).optional(),
  last_name: z.string().max(100).optional(),
  email,
  password,
  referral_code: z.string().max(20).optional(),
});
export type RegisterValues = z.infer<typeof registerSchema>;

export const forgotSchema = z.object({ email });
export type ForgotValues = z.infer<typeof forgotSchema>;

export const resetSchema = z
  .object({ new_password: password, confirm: z.string() })
  .refine((v) => v.new_password === v.confirm, {
    path: ["confirm"],
    message: "Passwords do not match.",
  });
export type ResetValues = z.infer<typeof resetSchema>;
