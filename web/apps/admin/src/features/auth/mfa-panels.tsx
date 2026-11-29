"use client";

import { Alert, Button, FormField } from "@platform/ui";
import { useState } from "react";

import { useMfaSignIn } from "./api";

function formatSecret(secret: string): string {
  return secret.replace(/(.{4})/g, "$1 ").trim();
}

/** Second sign-in step: 6-digit code or a recovery code. */
export function MfaCodeStep({ mfaToken, onDone }: { mfaToken: string; onDone: () => void }) {
  const { verify } = useMfaSignIn();
  const [code, setCode] = useState("");
  return (
    <form
      className="grid gap-4"
      noValidate
      onSubmit={async (e) => {
        e.preventDefault();
        await verify.mutateAsync({ mfaToken, code }).then(onDone, () => undefined);
      }}
    >
      <p className="text-sm text-muted-foreground">
        Enter the 6-digit code from your authenticator app, or one of your recovery codes.
      </p>
      {verify.error ? <Alert variant="destructive">{verify.error.message}</Alert> : null}
      <FormField
        label="Authentication code"
        name="code"
        inputMode="numeric"
        autoComplete="one-time-code"
        autoFocus
        value={code}
        onChange={(e) => setCode(e.target.value)}
      />
      <Button type="submit" disabled={verify.isPending || code.length < 6}>
        Verify
      </Button>
    </form>
  );
}

/**
 * Authenticator enrolment. With `mfaToken` it runs during sign-in (mandatory MFA);
 * without it, for an already signed-in user (account page).
 */
export function MfaEnrollment({ mfaToken, onDone }: { mfaToken?: string; onDone: () => void }) {
  const { startEnrollment, confirmEnrollment } = useMfaSignIn();
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState<string[] | null>(null);
  const setup = startEnrollment.data;

  if (recovery) {
    return (
      <div className="grid gap-4">
        <Alert variant="success">Two-step sign-in is on.</Alert>
        <p className="text-sm">
          Save these recovery codes somewhere safe. Each works once if you lose your device. They
          will not be shown again.
        </p>
        <ul className="grid grid-cols-2 gap-1 rounded-md border border-border bg-muted p-3 font-mono text-sm">
          {recovery.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
        <Button onClick={onDone}>I have saved my codes</Button>
      </div>
    );
  }

  if (!setup) {
    return (
      <div className="grid gap-4">
        <p className="text-sm text-muted-foreground">
          {mfaToken
            ? "Platform staff must use two-step sign-in. Set up an authenticator app to continue."
            : "Protect your account with an authenticator app (Google Authenticator, 1Password, …)."}
        </p>
        {startEnrollment.error ? (
          <Alert variant="destructive">{startEnrollment.error.message}</Alert>
        ) : null}
        <Button onClick={() => startEnrollment.mutate(mfaToken)} disabled={startEnrollment.isPending}>
          Set up authenticator
        </Button>
      </div>
    );
  }

  return (
    <form
      className="grid gap-4"
      noValidate
      onSubmit={async (e) => {
        e.preventDefault();
        const result = await confirmEnrollment
          .mutateAsync({ code, ...(mfaToken ? { mfaToken } : {}) })
          .catch(() => null);
        if (result) setRecovery(result.recovery_codes);
      }}
    >
      <ol className="list-decimal space-y-2 pl-5 text-sm">
        <li>
          In your authenticator app, add an account using this setup key:
          <div className="mt-1 select-all rounded-md border border-border bg-muted px-3 py-2 font-mono">
            {formatSecret(setup.secret)}
          </div>
          <a className="mt-1 inline-block text-xs underline" href={setup.otpauth_uri}>
            Open in authenticator app (on this device)
          </a>
        </li>
        <li>Enter the 6-digit code it shows.</li>
      </ol>
      {confirmEnrollment.error ? (
        <Alert variant="destructive">{confirmEnrollment.error.message}</Alert>
      ) : null}
      <FormField
        label="Authentication code"
        name="code"
        inputMode="numeric"
        autoComplete="one-time-code"
        value={code}
        onChange={(e) => setCode(e.target.value)}
      />
      <Button type="submit" disabled={confirmEnrollment.isPending || code.length < 6}>
        Turn on two-step sign-in
      </Button>
    </form>
  );
}
