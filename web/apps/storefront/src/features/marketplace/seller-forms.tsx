"use client";

import * as storeApi from "@platform/api-client/store";
import { ApiError, apiFetch } from "@platform/api-client/http";
import { Alert, Button, FormField } from "@platform/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { AuthCard } from "@/components/auth-card";

function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

const EMPTY = {
  business_name: "", display_name: "", contact_name: "", email: "", phone: "", gstin: "", pan: "", description: "",
  bank_account_name: "", bank_ifsc: "", bank_account_number: "",
  line1: "", line2: "", city: "", state: "", postal_code: "",
};

/** Public seller application (/sell). Shown only while the store runs a marketplace. */
export function SellerApplyForm() {
  const info = useQuery({ queryKey: ["/api/v1/store/marketplace"], queryFn: async ({ signal }) => (await storeApi.marketplaceRetrieve({ signal })).data });
  const [v, setV] = useState(EMPTY);
  const apply = useMutation({
    mutationFn: async () => {
      const { line1, line2, city, state, postal_code, ...rest } = v;
      return (await storeApi.sellersApplyCreate({
        ...rest,
        pickup_address: { full_name: v.contact_name, phone: v.phone, line1, line2, city, state, postal_code },
      })).data;
    },
  });
  if (info.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (!info.data?.enabled) {
    return <AuthCard title="Sell with us"><p className="text-sm">This store is not accepting sellers right now.</p></AuthCard>;
  }
  if (apply.isSuccess) {
    return <AuthCard title="Application received"><Alert variant="success">{apply.data.message}</Alert></AuthCard>;
  }
  const errors = fieldErrors(apply.error);
  const field = (name: keyof typeof EMPTY, label: string, extra: Record<string, unknown> = {}) => (
    <FormField label={label} name={name} value={v[name]} error={errors[name] ?? errors[`pickup_address.${name}`]}
      onChange={(e) => setV({ ...v, [name]: e.target.value })} {...extra} />
  );
  return (
    <AuthCard title="Sell with us" description="Tell us about your business. We review every application and email you once you are approved.">
      {apply.error && !Object.keys(errors).length ? <Alert variant="destructive">{(apply.error as Error).message}</Alert> : null}
      {Object.keys(errors).length ? <Alert variant="destructive">Please fix the highlighted fields.</Alert> : null}
      <form className="grid gap-4" noValidate onSubmit={(e) => { e.preventDefault(); apply.mutate(); }}>
        <fieldset className="grid gap-3">
          <legend className="mb-1 font-medium">Business</legend>
          {field("display_name", "Shop name (shown to customers)")}
          {field("business_name", "Registered business name")}
          {field("gstin", "GSTIN (optional)", { autoCapitalize: "characters" })}
          {field("pan", "PAN", { autoCapitalize: "characters" })}
          <label className="grid gap-1 text-sm">About your shop (optional)
            <textarea className="min-h-20 rounded-md border border-border p-2" maxLength={2000} value={v.description} onChange={(e) => setV({ ...v, description: e.target.value })} />
          </label>
        </fieldset>
        <fieldset className="grid gap-3">
          <legend className="mb-1 font-medium">Contact</legend>
          {field("contact_name", "Your name", { autoComplete: "name" })}
          {field("email", "Email", { type: "email", autoComplete: "email" })}
          {field("phone", "Mobile number", { type: "tel", autoComplete: "tel" })}
        </fieldset>
        <fieldset className="grid gap-3">
          <legend className="mb-1 font-medium">Pickup address</legend>
          {field("line1", "Address line 1")}
          {field("line2", "Address line 2 (optional)")}
          {field("city", "City")}
          {field("state", "State")}
          {field("postal_code", "PIN code", { inputMode: "numeric" })}
        </fieldset>
        <fieldset className="grid gap-3">
          <legend className="mb-1 font-medium">Bank account for payouts</legend>
          {field("bank_account_name", "Account holder name")}
          {field("bank_ifsc", "IFSC", { autoCapitalize: "characters" })}
          {field("bank_account_number", "Account number", { inputMode: "numeric", autoComplete: "off" })}
          <p className="text-xs text-muted-foreground">Your account number is stored encrypted and only the last four digits are ever shown.</p>
        </fieldset>
        <Button type="submit" disabled={apply.isPending}>Submit application</Button>
      </form>
    </AuthCard>
  );
}

/** Seller invitation / password reset link target (seller accounts sign in from the seller app). */
export function SellerResetForm() {
  const token = useSearchParams().get("token") ?? "";
  const [pw, setPw] = useState("");
  const [confirm, setConfirm] = useState("");
  const reset = useMutation({
    mutationFn: () => apiFetch<unknown>("/api/v1/seller/auth/password/reset", { method: "POST", body: JSON.stringify({ token, new_password: pw }), headers: { "Content-Type": "application/json" } }),
  });
  if (!token) return <AuthCard title="Set your seller password"><Alert variant="destructive">This link is incomplete.</Alert></AuthCard>;
  const mismatch = confirm.length > 0 && confirm !== pw;
  return (
    <AuthCard title="Set your seller password">
      {reset.isSuccess ? (
        <Alert variant="success">Password saved. Sign in with your email in the seller app.</Alert>
      ) : (
        <form className="grid gap-4" noValidate onSubmit={(e) => { e.preventDefault(); if (!mismatch && pw.length >= 10) reset.mutate(); }}>
          {reset.error ? <Alert variant="destructive">{Object.values(fieldErrors(reset.error))[0] ?? (reset.error as Error).message}</Alert> : null}
          <FormField label="New password" name="new_password" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)}
            error={pw.length > 0 && pw.length < 10 ? "Use at least 10 characters." : undefined} />
          <FormField label="Confirm password" name="confirm" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)}
            error={mismatch ? "Passwords do not match." : undefined} />
          <Button type="submit" disabled={reset.isPending}>Save password</Button>
        </form>
      )}
    </AuthCard>
  );
}
