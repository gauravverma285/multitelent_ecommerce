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
import { useRouter, useSearchParams } from "next/navigation";
import { useForm } from "react-hook-form";

import type { Surface } from "@/lib/host";

import { useLogin } from "./api";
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
  const form = useForm<LoginValues>({ resolver: zodResolver(loginSchema) });

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      await login.mutateAsync(values);
      router.replace(safeNext(params.get("next")));
    } catch {
      /* surfaced below */
    }
  });

  const error = login.error instanceof ApiError ? login.error : null;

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
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
