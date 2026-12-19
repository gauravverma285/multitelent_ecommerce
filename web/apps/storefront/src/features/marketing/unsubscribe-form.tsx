"use client";

import * as storeApi from "@platform/api-client/store";
import { Alert, Button } from "@platform/ui";
import { useMutation } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";

import { AuthCard } from "@/components/auth-card";

/** One-click opt-out from marketing email (cart reminders and offers). A button (POST) so mail
 * scanners that open links do not unsubscribe people by accident. */
export function UnsubscribeForm() {
  const token = useSearchParams().get("token") ?? "";
  const unsub = useMutation({ mutationFn: () => storeApi.marketingUnsubscribeCreate({ token }) });
  return (
    <AuthCard title="Unsubscribe from marketing emails">
      {!token ? (
        <Alert variant="destructive">This link is incomplete.</Alert>
      ) : unsub.isSuccess ? (
        <Alert variant="success">You will not get marketing emails from us any more. You can turn offers back on from your account.</Alert>
      ) : (
        <>
          <p className="text-sm">Stop emails about offers and items left in your cart? Order emails are not affected.</p>
          {unsub.isError ? <Alert variant="destructive">This link is not valid.</Alert> : null}
          <Button onClick={() => unsub.mutate()} disabled={unsub.isPending}>Unsubscribe</Button>
        </>
      )}
    </AuthCard>
  );
}
