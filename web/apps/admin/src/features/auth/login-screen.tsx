"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ApiError } from "@platform/api-client/http";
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
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";

import type { Surface } from "@/lib/host";

import { type LoginOutcome, useLogin } from "./api";
import { MfaCodeStep, MfaEnrollment } from "./mfa-panels";
import { loginSchema, type LoginValues } from "./schemas";

const COPY: Record<Surface, { title: string; description: string }> = {
  console: { title: "Platform console", description: "Sign in with your platform account." },
  tenant: { title: "Store admin", description: "Sign in to manage your store." },
};

/** Only allow same-app relative redirects (prevents open redirects). */
function safeNext(raw: string | null): string {
  return raw && raw.startsWith("/") && !raw.startsWith("//") ? raw : "/";
}

export function LoginScreen({ surface }: { surface: Surface }) {
  const router = useRouter();
  const params = useSearchParams();
  const login = useLogin(surface);
  const queryClient = useQueryClient();
  const form = useForm<LoginValues>({ resolver: zodResolver(loginSchema) });
  const [challenge, setChallenge] = useState<LoginOutcome | null>(null);

  const finish = async () => {
    await queryClient.invalidateQueries();
    router.replace(safeNext(params.get("next")));
  };

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      const outcome = await login.mutateAsync(values);
      if (outcome.kind === "signed_in") await finish();
      else setChallenge(outcome);
    } catch {
      /* surfaced below */
    }
  });

  const error = login.error instanceof ApiError ? login.error : null;

  if (challenge && challenge.kind !== "signed_in") {
    return (
      <main className="flex min-h-screen items-center justify-center bg-muted p-4">
        <Card className="w-full max-w-md">
          <CardHeader>
            <CardTitle>Two-step sign-in</CardTitle>
          </CardHeader>
          <CardContent>
            {challenge.kind === "mfa_required" ? (
              <MfaCodeStep mfaToken={challenge.mfaToken} onDone={finish} />
            ) : (
              <MfaEnrollment mfaToken={challenge.mfaToken} onDone={finish} />
            )}
          </CardContent>
        </Card>
      </main>
    );
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-muted p-4">
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle>{COPY[surface].title}</CardTitle>
          <CardDescription>{COPY[surface].description}</CardDescription>
        </CardHeader>
        <CardContent>
          <form className="grid gap-4" onSubmit={onSubmit} noValidate>
            {error ? <Alert variant="destructive">{error.message}</Alert> : null}
            <FormField
              label="Email"
              type="email"
              autoComplete="username"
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
            {surface === "tenant" ? (
              <Link href="/forgot-password" className="text-center text-sm underline">
                Forgot password?
              </Link>
            ) : null}
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
