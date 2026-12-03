"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, Field, FormField, PageHeader, Select } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

const KEY = ["/api/v1/admin/settings/email"];

const PRESETS: { label: string; host: string; port: number; security: adminApi.SecurityEnum }[] = [
  { label: "Gmail / Google Workspace", host: "smtp.gmail.com", port: 587, security: "starttls" },
  { label: "Microsoft 365 / Outlook", host: "smtp.office365.com", port: 587, security: "starttls" },
  { label: "Zoho Mail (India)", host: "smtp.zoho.in", port: 465, security: "ssl" },
  { label: "Brevo", host: "smtp-relay.brevo.com", port: 587, security: "starttls" },
];

function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return Object.keys(err.fields).length ? "Please fix the highlighted fields." : err.message;
  return err instanceof Error ? err.message : "Something went wrong.";
}

export function EmailSettingsScreen() {
  const q = useQuery({ queryKey: KEY, queryFn: async ({ signal }) => (await adminApi.settingsEmailRetrieve({ signal })).data });
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Email settings"
        description="Send your store's emails (account invitations, password resets, reminders and updates) from your own email address."
      />
      {q.data ? <EmailForm key={JSON.stringify(q.data)} initial={q.data} /> : <p className="text-sm text-muted-foreground">Loading…</p>}
    </div>
  );
}

function EmailForm({ initial }: { initial: adminApi.EmailSettings }) {
  const qc = useQueryClient();
  const { me } = useSession();
  const [v, setV] = useState({
    enabled: initial.enabled,
    host: initial.host,
    port: initial.port,
    security: initial.security,
    username: initial.username,
    from_email: initial.from_email,
    from_name: initial.from_name,
    reply_to: initial.reply_to,
  });
  const [password, setPassword] = useState("");
  const set = <K extends keyof typeof v>(k: K, value: (typeof v)[K]) => setV((s) => ({ ...s, [k]: value }));

  const save = useMutation({
    mutationFn: async () => (await adminApi.settingsEmailPartialUpdate({ ...v, ...(password ? { password } : {}) })).data,
    onSuccess: (d) => { setPassword(""); qc.setQueryData(KEY, d); },
  });
  const test = useMutation({
    mutationFn: async () => (await adminApi.settingsEmailTestCreate()).data,
    onSuccess: (d) => qc.setQueryData(KEY, d),
    onError: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const errs = fieldErrors(save.error);
  const busy = save.isPending || test.isPending;

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            Status
            {initial.enabled ? <Badge tone="success">Using your email server</Badge> : <Badge tone="neutral">Using the platform sender</Badge>}
          </CardTitle>
        </CardHeader>
        <CardContent className="grid gap-2 text-sm">
          {initial.enabled ? (
            <p>Emails are sent from <strong>{initial.from_email || initial.username}</strong>. If your server fails, they are sent by the platform instead, so customers still receive them.</p>
          ) : (
            <p>Emails are sent by the platform from <strong>{initial.platform_sender}</strong> with your store&apos;s name. Set up your own server below to send from your address.</p>
          )}
          {initial.last_tested_at ? (
            <p className="text-muted-foreground">
              Last test {formatDateTime(initial.last_tested_at)}: {initial.last_test_ok ? "sent successfully" : "failed"}.
            </p>
          ) : null}
          {initial.last_error ? (
            <Alert variant="destructive">Last problem ({formatDateTime(initial.last_error_at)}): {initial.last_error}</Alert>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle className="text-base">Your email server (SMTP)</CardTitle></CardHeader>
        <CardContent>
          <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
            {save.error ? <Alert variant="destructive">{errText(save.error)}</Alert> : null}
            {save.isSuccess ? <Alert variant="success">Email settings saved. Send a test email to check them.</Alert> : null}
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-muted-foreground">Fill in for:</span>
              {PRESETS.map((p) => (
                <Button key={p.label} type="button" size="sm" variant="outline" onClick={() => setV((s) => ({ ...s, host: p.host, port: p.port, security: p.security }))}>
                  {p.label}
                </Button>
              ))}
            </div>
            <div className="grid items-start gap-4 md:grid-cols-3">
              <FormField label="SMTP server" name="smtp-host" placeholder="smtp.gmail.com" value={v.host} error={errs.host} onChange={(e) => set("host", e.target.value)} />
              <FormField label="Port" name="smtp-port" type="number" value={v.port} error={errs.port} onChange={(e) => set("port", Number(e.target.value))} />
              <Field label="Security" htmlFor="smtp-security" error={errs.security}>
                <Select id="smtp-security" value={v.security} onChange={(e) => set("security", e.target.value as adminApi.SecurityEnum)}>
                  <option value="starttls">STARTTLS (port 587)</option>
                  <option value="ssl">SSL/TLS (port 465)</option>
                </Select>
              </Field>
              <FormField label="Username" name="smtp-username" autoComplete="off" placeholder="you@yourstore.com" value={v.username} error={errs.username} onChange={(e) => set("username", e.target.value)} />
              <FormField
                label="Password"
                name="smtp-password"
                type="password"
                autoComplete="new-password"
                value={password}
                error={errs.password}
                hint={initial.password_set ? "Saved. Leave empty to keep it." : "For Gmail, use an App password."}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
            <div className="grid items-start gap-4 md:grid-cols-3">
              <FormField label="Send from (email)" name="smtp-from" type="email" placeholder="Same as username" value={v.from_email} error={errs.from_email} onChange={(e) => set("from_email", e.target.value)} />
              <FormField label="Sender name" name="smtp-from-name" placeholder="Your store name" value={v.from_name} error={errs.from_name} onChange={(e) => set("from_name", e.target.value)} />
              <FormField label="Replies go to (optional)" name="smtp-reply-to" type="email" value={v.reply_to} error={errs.reply_to} onChange={(e) => set("reply_to", e.target.value)} />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={v.enabled} onChange={(e) => set("enabled", e.target.checked)} /> Send my store&apos;s emails through this server
            </label>
            <p className="text-xs text-muted-foreground">
              The password is encrypted and never shown again. Only public mail servers on ports 587, 465, 2525 or 25 with an encrypted connection are allowed. Gmail requires two-step verification and an App password, and sends from the account&apos;s own address.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={busy}>Save email settings</Button>
              <Button type="button" variant="outline" disabled={busy || !initial.host} onClick={() => test.mutate()}>
                {test.isPending ? "Sending…" : "Send test email"}
              </Button>
            </div>
            {test.isSuccess ? <Alert variant="success">Test email sent to {me.user.email}. Check the inbox (and spam folder).</Alert> : null}
            {test.error ? <Alert variant="destructive">Test failed: {errText(test.error)}</Alert> : null}
          </form>
        </CardContent>
      </Card>
    </>
  );
}
