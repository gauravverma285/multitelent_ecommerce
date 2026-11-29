"use client";

import { Alert, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, FormField } from "@platform/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useMfaSignIn } from "./api";
import { MfaEnrollment } from "./mfa-panels";
import { useSession } from "./require-session";

/** Console account card: enable or disable two-step sign-in. */
export function MfaSettingsCard() {
  const { me } = useSession();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { disable } = useMfaSignIn();
  const [enrolling, setEnrolling] = useState(false);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const enabled = Boolean(me.user.mfa_enabled);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Two-step sign-in</CardTitle>
        <CardDescription>{enabled ? "On — an authenticator code is required at sign-in." : "Off"}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {!enabled && !enrolling ? <Button onClick={() => setEnrolling(true)}>Turn on</Button> : null}
        {enrolling ? (
          <MfaEnrollment
            onDone={async () => {
              setEnrolling(false);
              await queryClient.invalidateQueries();
            }}
          />
        ) : null}
        {enabled && !enrolling ? (
          <form
            className="grid gap-3"
            onSubmit={async (e) => {
              e.preventDefault();
              await disable.mutateAsync({ password, code }).then(async () => {
                queryClient.clear();
                router.replace("/login");
              }, () => undefined);
            }}
          >
            <p className="text-sm text-muted-foreground">
              To turn it off, confirm your password and a current code. You will be signed out everywhere.
            </p>
            {disable.error ? <Alert variant="destructive">{disable.error.message}</Alert> : null}
            <FormField label="Password" name="mfa-password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            <FormField label="Authentication code" name="mfa-code" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />
            <Button type="submit" variant="destructive" disabled={disable.isPending || !password || code.length < 6}>
              Turn off two-step sign-in
            </Button>
          </form>
        ) : null}
      </CardContent>
    </Card>
  );
}
