"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ApiError } from "@platform/api-client/http";
import { useAuthRegisterCreate } from "@platform/api-client/store";
import { Alert, Button, FormField } from "@platform/ui";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useForm } from "react-hook-form";

import { AuthCard } from "@/components/auth-card";

import { applyFieldErrors, useRefreshCustomer } from "./hooks";
import { registerSchema, type RegisterValues } from "./schemas";

export function RegisterForm() {
  const router = useRouter();
  const refresh = useRefreshCustomer();
  const register = useAuthRegisterCreate();
  // A guest's order page links here with ?email= so their orders join the account once verified.
  const email = useSearchParams().get("email") ?? undefined;
  const form = useForm<RegisterValues>({ resolver: zodResolver(registerSchema), defaultValues: { email } });

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      await register.mutateAsync({ data: { ...values, token_transport: "cookie" } });
      await refresh();
      router.replace("/account?welcome=1");
    } catch (err) {
      applyFieldErrors(err, form.setError as never);
    }
  });

  const generalError =
    register.error instanceof ApiError && !Object.keys(register.error.fields).length
      ? register.error
      : null;

  return (
    <AuthCard
      title="Create your account"
      footer={
        <>
          Already have an account?{" "}
          <Link href="/login" className="underline">
            Sign in
          </Link>
        </>
      }
    >
      <form className="grid gap-4" onSubmit={onSubmit} noValidate>
        {generalError ? <Alert variant="destructive">{generalError.message}</Alert> : null}
        <div className="grid grid-cols-2 gap-3">
          <FormField label="First name" autoComplete="given-name" {...form.register("first_name")} />
          <FormField label="Last name" autoComplete="family-name" {...form.register("last_name")} />
        </div>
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
          autoComplete="new-password"
          hint="At least 10 characters."
          error={form.formState.errors.password?.message}
          {...form.register("password")}
        />
        <Button type="submit" disabled={register.isPending}>
          {register.isPending ? "Creating account…" : "Create account"}
        </Button>
      </form>
    </AuthCard>
  );
}
