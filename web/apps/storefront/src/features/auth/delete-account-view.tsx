"use client";

import { useAccountDeleteCreate } from "@platform/api-client/store";
import { Alert, Button, Card, CardContent, CardHeader, CardTitle, FormField } from "@platform/ui";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { useCustomer } from "./hooks";

/** What deletion removes and keeps. Shown signed in and signed out (store listings link here). */
function WhatHappens() {
  return (
    <div className="grid gap-2 text-sm">
      <p>Deleting your account removes, straight away and for good:</p>
      <ul className="list-disc pl-5">
        <li>your name, email address, phone number and password;</li>
        <li>your saved addresses, wishlist and cart;</li>
        <li>reviews you wrote and your notification settings;</li>
        <li>the sign-in on every phone and browser.</li>
      </ul>
      <p>
        We keep the records of orders you placed (items, amounts and the delivery address on the
        invoice), because tax law requires us to. Orders that are on their way are still
        delivered, and updates go to the email address on the order.
      </p>
      <p>
        You can sign up again later with the same email address; it will be a new, empty account.
      </p>
    </div>
  );
}

export function DeleteAccountView() {
  const { customer, isLoading, signedOut } = useCustomer();
  const remove = useAccountDeleteCreate();
  const queryClient = useQueryClient();
  const [password, setPassword] = useState("");
  const [confirmed, setConfirmed] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    try {
      await remove.mutateAsync({ data: { password } });
    } catch {
      return; // shown below
    }
    await queryClient.resetQueries();
  }

  return (
    <div className="mx-auto grid max-w-xl gap-6">
      <Card>
        <CardHeader>
          <CardTitle>Delete your account</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4">
          {remove.isSuccess ? (
            <Alert variant="success">
              Your account is deleted. Thank you for shopping with us.{" "}
              <Link href="/" className="underline">Back to the store</Link>
            </Alert>
          ) : (
            <>
              <WhatHappens />
              {isLoading ? (
                <p className="text-sm text-muted-foreground">Loading…</p>
              ) : signedOut || !customer ? (
                <p className="text-sm">
                  <Link href="/login?next=/account/delete" className="underline">
                    Sign in
                  </Link>{" "}
                  to delete your account. Forgot your password?{" "}
                  <Link href="/forgot-password" className="underline">Reset it</Link> first.
                </p>
              ) : (
                <form className="grid gap-4" onSubmit={onSubmit} noValidate>
                  <p className="text-sm">
                    Signed in as <strong>{customer.email}</strong>.
                  </p>
                  {remove.isError ? (
                    <Alert variant="destructive">{remove.error.message}</Alert>
                  ) : null}
                  <FormField
                    label="Your password"
                    name="password"
                    type="password"
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                  <label className="flex items-start gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={confirmed}
                      onChange={(e) => setConfirmed(e.target.checked)}
                    />
                    <span>I understand this cannot be undone.</span>
                  </label>
                  <div className="flex gap-3">
                    <Button
                      type="submit"
                      variant="destructive"
                      disabled={!password || !confirmed || remove.isPending}
                    >
                      Delete my account
                    </Button>
                    <Link href="/account" className="self-center text-sm underline">
                      Cancel
                    </Link>
                  </div>
                </form>
              )}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
