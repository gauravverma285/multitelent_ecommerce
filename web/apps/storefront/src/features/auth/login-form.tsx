"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useAuthLoginCreate } from "@platform/api-client/store";
import { Alert, Button, FormField } from "@platform/ui";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useForm } from "react-hook-form";

import { AuthCard } from "@/components/auth-card";

import { safeNext, useRefreshCustomer } from "./hooks";
import { loginSchema, type LoginValues } from "./schemas";

export function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const refresh = useRefreshCustomer();
  const login = useAuthLoginCreate();
  const form = useForm<LoginValues>({ resolver: zodResolver(loginSchema) });

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      await login.mutateAsync({ data: { ...values, token_transport: "cookie" } });
      await refresh();
      router.replace(safeNext(params.get("next")));
    } catch {
      /* shown below */
    }
  });

  return (
    <AuthCard
      title="Sign in"
      footer={
        <div className="flex justify-between">
          <Link href="/forgot-password" className="underline">
            Forgot password?
          </Link>
          <Link href="/register" className="underline">
            Create an account
          </Link>
        </div>
      }
    >
      <form className="grid gap-4" onSubmit={onSubmit} noValidate>
        {login.error instanceof Error ? (
          <Alert variant="destructive">{login.error.message}</Alert>
        ) : null}
        <FormField
          label="Email"
          type="email"
          autoComplete="email"
          error={form.formState.errors.email?.message}
          {...form.register("email")}
        />
        <FormField
          label="Password"
          type="password"
          autoComplete="current-password"
          error={form.formState.errors.password?.message}
          {...form.register("password")}
        />
        <Button type="submit" disabled={login.isPending}>
          {login.isPending ? "Signing in…" : "Sign in"}
        </Button>
      </form>
    </AuthCard>
  );
}
