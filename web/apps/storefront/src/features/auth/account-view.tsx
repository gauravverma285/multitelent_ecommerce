"use client";

import Link from "next/link";

import { useAuthLogoutCreate } from "@platform/api-client/store";
import { Alert, Button, Card, CardContent, CardHeader, CardTitle } from "@platform/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect } from "react";

import { useCustomer } from "./hooks";
import { PointsCard } from "@/features/marketing/loyalty";
import { OffersCard } from "@/features/marketing/offers-card";
import { ReferralCard } from "@/features/marketing/referrals";

import { WhatsAppCard } from "./whatsapp-card";

export function AccountView() {
  const router = useRouter();
  const welcome = useSearchParams().get("welcome") === "1";
  const { customer, isLoading, signedOut } = useCustomer();
  const logout = useAuthLogoutCreate();
  const queryClient = useQueryClient();

  useEffect(() => {
    if (signedOut) router.replace("/login?next=/account");
  }, [signedOut, router]);

  if (isLoading || !customer) {
    return <p className="text-sm text-muted-foreground">Loading…</p>;
  }

  async function signOut() {
    await logout.mutateAsync({ data: {} }).catch(() => undefined);
    router.replace("/");
    // Not clear(): it drops cached data without notifying mounted components (the
    // header would keep showing the signed-out customer). reset() notifies and refetches.
    await queryClient.resetQueries();
  }

  return (
    <div className="mx-auto grid max-w-xl gap-6">
      {welcome ? (
        <Alert variant="success">
          Welcome! We sent a verification link to {customer.email}.
        </Alert>
      ) : null}
      <Card>
        <CardHeader>
          <CardTitle>My account</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-2 text-sm">
          <div>
            Name: {[customer.first_name, customer.last_name].filter(Boolean).join(" ") || "—"}
          </div>
          <div>Email: {customer.email}</div>
          <div>Email verified: {customer.email_verified ? "Yes" : "Not yet"}</div>
          <nav aria-label="Account sections" className="flex gap-4 pt-2">
            <Link className="underline" href="/account/addresses">Addresses</Link>
            <Link className="underline" href="/wishlist">Wishlist</Link>
            <Link className="underline" href="/account/orders">Orders</Link>
            <Link className="underline" href="/account/recently-viewed">Recently viewed</Link>
          </nav>
          <div className="flex items-center gap-4 pt-2">
            <Button variant="outline" onClick={signOut} disabled={logout.isPending}>
              Sign out
            </Button>
            <Link className="text-muted-foreground underline" href="/account/delete">
              Delete account
            </Link>
          </div>
        </CardContent>
      </Card>
      <PointsCard />
      <ReferralCard />
      <WhatsAppCard />
      <OffersCard />
    </div>
  );
}
