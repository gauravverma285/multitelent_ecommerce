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
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";

import { useChangePassword, useLogout } from "./api";
import { MfaSettingsCard } from "./mfa-settings";
import { useSession } from "./require-session";
import { changePasswordSchema, type ChangePasswordValues } from "./schemas";

export function AccountScreen() {
  const { me, surface } = useSession();
  const router = useRouter();
  const change = useChangePassword(surface);
  const logoutAll = useLogout(surface, { everywhere: true });
  const form = useForm<ChangePasswordValues>({ resolver: zodResolver(changePasswordSchema) });

  const onSubmit = form.handleSubmit(async ({ current_password, new_password }) => {
    try {
      await change.mutateAsync({ current_password, new_password });
      router.replace("/login");
    } catch (err) {
      if (err instanceof ApiError) {
        for (const [field, messages] of Object.entries(err.fields)) {
          form.setError(field as keyof ChangePasswordValues, { message: messages.join(" ") });
        }
      }
    }
  });

  async function signOutEverywhere() {
    await logoutAll.mutateAsync().catch(() => undefined);
    router.replace("/login");
  }

  const apiError =
    change.error instanceof ApiError && !Object.keys(change.error.fields).length
      ? change.error
      : null;

  return (
    <div className="grid max-w-2xl gap-6">
      <Card>
        <CardHeader>
          <CardTitle>Profile</CardTitle>
          <CardDescription>{me.user.email}</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-1 text-sm">
          <div>Name: {[me.user.first_name, me.user.last_name].filter(Boolean).join(" ") || "—"}</div>
          <div>Account type: {me.user.principal_type.replace("_", " ")}</div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Change password</CardTitle>
          <CardDescription>You will be signed out of every device afterwards.</CardDescription>
        </CardHeader>
        <CardContent>
          <form className="grid gap-4" onSubmit={onSubmit} noValidate>
            {apiError ? <Alert variant="destructive">{apiError.message}</Alert> : null}
            <FormField
              label="Current password"
              type="password"
              autoComplete="current-password"
              error={form.formState.errors.current_password?.message}
              {...form.register("current_password")}
            />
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
              error={form.formState.errors.confirm_password?.message}
              {...form.register("confirm_password")}
            />
            <Button type="submit" disabled={change.isPending}>
              Update password
            </Button>
          </form>
        </CardContent>
      </Card>

      {surface === "console" ? <MfaSettingsCard /> : null}

      <Card>
        <CardHeader>
          <CardTitle>Sessions</CardTitle>
          <CardDescription>Sign out of this account on every browser and device.</CardDescription>
        </CardHeader>
        <CardContent>
          <Button variant="destructive" onClick={signOutEverywhere} disabled={logoutAll.isPending}>
            Sign out everywhere
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
