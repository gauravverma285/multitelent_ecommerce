"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import {
  useAuthPasswordForgotCreate,
  useAuthPasswordResetCreate,
  useAuthVerifyEmailCreate,
} from "@platform/api-client/store";
import { Alert, Button, FormField } from "@platform/ui";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef } from "react";
import { useForm } from "react-hook-form";

import { AuthCard } from "@/components/auth-card";

import { applyFieldErrors, useRefreshCustomer } from "./hooks";
import { forgotSchema, resetSchema, type ForgotValues, type ResetValues } from "./schemas";

export function VerifyEmail() {
  const token = useSearchParams().get("token") ?? "";
  const verify = useAuthVerifyEmailCreate();
  const refresh = useRefreshCustomer();
  const started = useRef(false);

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    verify.mutate({ data: { token } }, { onSuccess: () => void refresh() });
  }, [token, verify, refresh]);

  return (
    <AuthCard title="Verify your email">
      {!token ? (
        <Alert variant="destructive">This verification link is incomplete.</Alert>
      ) : verify.isSuccess ? (
        <Alert variant="success">
          Your email is verified. <Link href="/account" className="underline">Go to your account</Link>
        </Alert>
      ) : verify.isError ? (
        <Alert variant="destructive">{verify.error.message}</Alert>
      ) : (
        <p className="text-sm text-muted-foreground">Verifying…</p>
      )}
    </AuthCard>
  );
}

export function ForgotPasswordForm() {
  const forgot = useAuthPasswordForgotCreate();
  const form = useForm<ForgotValues>({ resolver: zodResolver(forgotSchema) });
  const onSubmit = form.handleSubmit((values) => forgot.mutateAsync({ data: values }).catch(() => {}));

  return (
    <AuthCard title="Reset your password" description="We'll email you a link to choose a new one.">
      {forgot.isSuccess ? (
        <Alert variant="success">
          If an account exists for that email, a reset link is on its way.
        </Alert>
      ) : (
        <form className="grid gap-4" onSubmit={onSubmit} noValidate>
          {forgot.isError ? <Alert variant="destructive">{forgot.error.message}</Alert> : null}
          <FormField
            label="Email"
            type="email"
            autoComplete="email"
            error={form.formState.errors.email?.message}
            {...form.register("email")}
          />
          <Button type="submit" disabled={forgot.isPending}>
            Send reset link
          </Button>
        </form>
      )}
    </AuthCard>
  );
}

export function ResetPasswordForm() {
  const token = useSearchParams().get("token") ?? "";
  const reset = useAuthPasswordResetCreate();
  const form = useForm<ResetValues>({ resolver: zodResolver(resetSchema) });
  const onSubmit = form.handleSubmit(async ({ new_password }) => {
    try {
      await reset.mutateAsync({ data: { token, new_password } });
    } catch (err) {
      applyFieldErrors(err, form.setError as never);
    }
  });

  if (!token) {
    return (
      <AuthCard title="Choose a new password">
        <Alert variant="destructive">This reset link is incomplete.</Alert>
      </AuthCard>
    );
  }
  return (
    <AuthCard title="Choose a new password">
      {reset.isSuccess ? (
        <Alert variant="success">
          Password updated. <Link href="/login" className="underline">Sign in</Link>
        </Alert>
      ) : (
        <form className="grid gap-4" onSubmit={onSubmit} noValidate>
          {reset.isError && !form.formState.errors.new_password ? (
            <Alert variant="destructive">{reset.error.message}</Alert>
          ) : null}
          <FormField
            label="New password"
            type="password"
            autoComplete="new-password"
            error={form.formState.errors.new_password?.message}
            {...form.register("new_password")}
          />
          <FormField
            label="Confirm new password"
            type="password"
            autoComplete="new-password"
            error={form.formState.errors.confirm?.message}
            {...form.register("confirm")}
          />
          <Button type="submit" disabled={reset.isPending}>
            Update password
          </Button>
        </form>
      )}
    </AuthCard>
  );
}
