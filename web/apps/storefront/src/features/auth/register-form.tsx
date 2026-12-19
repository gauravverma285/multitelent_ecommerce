"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ApiError } from "@platform/api-client/http";
import { useAuthRegisterCreate, useReferralsCodesRetrieve } from "@platform/api-client/store";
import { Alert, Button, FormField } from "@platform/ui";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect } from "react";
import { useForm, useWatch } from "react-hook-form";

import { AuthCard } from "@/components/auth-card";
import { useReferrals } from "@/features/marketing/referrals";
import { codeFromCookie, normalizeCode } from "@/lib/referrals";

import { applyFieldErrors, useRefreshCustomer } from "./hooks";
import { registerSchema, type RegisterValues } from "./schemas";

export function RegisterForm() {
  const router = useRouter();
  const refresh = useRefreshCustomer();
  const register = useAuthRegisterCreate();
  // A guest's order page links here with ?email= so their orders join the account once verified.
  const params = useSearchParams();
  const email = params.get("email") ?? undefined;
  const form = useForm<RegisterValues>({ resolver: zodResolver(registerSchema), defaultValues: { email } });
  // Phase 14: a friend's code from their /r/<code> link (?ref=, or the 30-day cookie).
  const referrals = useReferrals();
  const offersReferrals = referrals.data?.enabled === true;
  const fromLink = normalizeCode(params.get("ref"));
  useEffect(() => {
    const code = fromLink || codeFromCookie(document.cookie);
    if (code && !form.getValues("referral_code")) form.setValue("referral_code", code);
  }, [fromLink, form]);
  const typed = normalizeCode(useWatch({ control: form.control, name: "referral_code" }));
  const check = useReferralsCodesRetrieve(typed, { query: { enabled: offersReferrals && !!typed, staleTime: 60_000, retry: false } });
  const invite = check.data?.data;

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      const referral_code = offersReferrals ? normalizeCode(values.referral_code) : "";
      await register.mutateAsync({ data: { ...values, referral_code, token_transport: "cookie" } });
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
        {offersReferrals ? (
          <FormField
            label="Referral code (optional)"
            autoComplete="off"
            data-testid="referral-code-input"
            hint={
              invite?.valid
                ? `${invite.referrer_name ? `Invited by ${invite.referrer_name}. ` : ""}${invite.friend_offer ? `You get ${invite.friend_offer} once you verify your email.` : ""}`
                : typed && invite && !invite.valid
                  ? "We don't recognise this code. You can still create your account."
                  : "From a friend's invitation."
            }
            {...form.register("referral_code")}
          />
        ) : null}
        <Button type="submit" disabled={register.isPending}>
          {register.isPending ? "Creating account…" : "Create account"}
        </Button>
      </form>
    </AuthCard>
  );
}
