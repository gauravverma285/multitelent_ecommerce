"use client";

import * as storeApi from "@platform/api-client/store";
import { Alert, Button } from "@platform/ui";
import { useMutation } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";

import { AuthCard } from "@/components/auth-card";

/** One-click opt-out from cart reminders. A button (POST) so mail scanners that open links
 * do not unsubscribe people by accident. */
export function UnsubscribeForm() {
  const token = useSearchParams().get("token") ?? "";
  const unsub = useMutation({ mutationFn: () => storeApi.marketingUnsubscribeCreate({ token }) });
  return (
    <AuthCard title="Unsubscribe from reminders">
      {!token ? (
        <Alert variant="destructive">This link is incomplete.</Alert>
      ) : unsub.isSuccess ? (
        <Alert variant="success">You will not get cart reminders from us any more.</Alert>
      ) : (
        <>
          <p className="text-sm">Stop emails reminding you about items left in your cart? Order emails are not affected.</p>
          {unsub.isError ? <Alert variant="destructive">This link is not valid.</Alert> : null}
          <Button onClick={() => unsub.mutate()} disabled={unsub.isPending}>Unsubscribe</Button>
        </>
      )}
    </AuthCard>
  );
}
