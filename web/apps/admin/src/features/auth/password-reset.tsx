"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ApiError } from "@platform/api-client/http";
import * as adminApi from "@platform/api-client/admin";
import * as platformApi from "@platform/api-client/platform";
import {
  Alert,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  FormField,
} from "@platform/ui";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useForm } from "react-hook-form";
import { z } from "zod";

import type { Surface } from "@/lib/host";

import { newPasswordSchema } from "./schemas";

/** Console (platform staff) and store admin share these screens; only the API namespace differs. */
function hooks(surface: Surface) {
  return surface === "console"
    ? { forgot: platformApi.useAuthPasswordForgotCreate, reset: platformApi.useAuthPasswordResetCreate }
    : { forgot: adminApi.useAuthPasswordForgotCreate, reset: adminApi.useAuthPasswordResetCreate };
}

function Shell({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-muted p-4">
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle>{title}</CardTitle>
          {description ? <CardDescription>{description}</CardDescription> : null}
        </CardHeader>
        <CardContent className="grid gap-4">{children}</CardContent>
      </Card>
    </main>
  );
}

const forgotSchema = z.object({ email: z.email("Enter a valid email address.") });

export function StaffForgotPassword({ surface = "tenant" }: { surface?: Surface }) {
  const forgot = hooks(surface).forgot();
  const form = useForm<z.infer<typeof forgotSchema>>({ resolver: zodResolver(forgotSchema) });
  return (
    <Shell title="Reset your password" description="We'll email you a link to choose a new one.">
      {forgot.isSuccess ? (
        <Alert variant="success">If an account exists for that email, a link is on its way.</Alert>
      ) : (
        <form
          className="grid gap-4"
          noValidate
          onSubmit={form.handleSubmit((v) => forgot.mutateAsync({ data: v }).catch(() => undefined))}
        >
          {forgot.error ? <Alert variant="destructive">{forgot.error.message}</Alert> : null}
          <FormField
            label="Email"
            type="email"
            autoComplete="username"
            error={form.formState.errors.email?.message}
            {...form.register("email")}
          />
          <Button type="submit" disabled={forgot.isPending}>
            Send link
          </Button>
        </form>
      )}
      <Link href="/login" className="text-center text-sm underline">
        Back to sign in
      </Link>
    </Shell>
  );
}

const resetSchema = z
  .object({ new_password: newPasswordSchema, confirm: z.string() })
  .refine((v) => v.new_password === v.confirm, { path: ["confirm"], message: "Passwords do not match." });

export function StaffResetPassword({ surface = "tenant" }: { surface?: Surface }) {
  const token = useSearchParams().get("token") ?? "";
  const reset = hooks(surface).reset();
  const form = useForm<z.infer<typeof resetSchema>>({ resolver: zodResolver(resetSchema) });

  if (!token) {
    return (
      <Shell title="Choose a password">
        <Alert variant="destructive">This link is incomplete.</Alert>
      </Shell>
    );
  }
  return (
    <Shell title="Choose a password">
      {reset.isSuccess ? (
        <Alert variant="success">
          Password saved.{" "}
          <Link href="/login" className="underline">
            Sign in
          </Link>
        </Alert>
      ) : (
        <form
          className="grid gap-4"
          noValidate
          onSubmit={form.handleSubmit(async ({ new_password }) => {
            try {
              await reset.mutateAsync({ data: { token, new_password } });
            } catch (err) {
              const messages = err instanceof ApiError ? err.fields.new_password : undefined;
              if (messages) form.setError("new_password", { message: messages.join(" ") });
            }
          })}
        >
          {reset.error && !form.formState.errors.new_password ? (
            <Alert variant="destructive">{reset.error.message}</Alert>
          ) : null}
          <FormField
            label="New password"
            type="password"
            autoComplete="new-password"
            hint="At least 10 characters."
            error={form.formState.errors.new_password?.message}
            {...form.register("new_password")}
          />
          <FormField
            label="Confirm password"
            type="password"
            autoComplete="new-password"
            error={form.formState.errors.confirm?.message}
            {...form.register("confirm")}
          />
          <Button type="submit" disabled={reset.isPending}>
            Save password
          </Button>
        </form>
      )}
    </Shell>
  );
}
