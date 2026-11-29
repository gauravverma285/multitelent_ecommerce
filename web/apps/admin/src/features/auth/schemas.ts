import { z } from "zod";

export const loginSchema = z.object({
  email: z.email("Enter a valid email address.").max(254),
  password: z.string().min(1, "Enter your password.").max(256),
});
export type LoginValues = z.infer<typeof loginSchema>;

/** Mirrors the backend password policy (min length 10, not all digits). */
export const newPasswordSchema = z
  .string()
  .min(10, "Use at least 10 characters.")
  .max(256)
  .refine((v) => !/^\d+$/.test(v), "Password cannot be entirely numeric.");

export const changePasswordSchema = z
  .object({
    current_password: z.string().min(1, "Enter your current password."),
    new_password: newPasswordSchema,
    confirm_password: z.string(),
  })
  .refine((v) => v.new_password === v.confirm_password, {
    path: ["confirm_password"],
    message: "Passwords do not match.",
  });
export type ChangePasswordValues = z.infer<typeof changePasswordSchema>;
