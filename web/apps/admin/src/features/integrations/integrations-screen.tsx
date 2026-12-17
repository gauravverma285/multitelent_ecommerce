"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
  Field,
  FormField,
  PageHeader,
  Select,
  TD,
  TH,
  THead,
  Table,
} from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { CallbackToken, CourierSettingsCard } from "@/features/orders/courier";
import { WhatsAppSettingsCard } from "./whatsapp";
import { formatDateTime } from "@/lib/format";

import {
  deliveryText,
  emptyRates,
  errorMap,
  type FormState,
  initialForm,
  KIND_LABEL,
  ratesPayload,
  type RatesForm,
  secretHint,
  statusBadge,
  toPayload,
} from "./model";

const PROVIDERS = ["/api/v1/admin/integrations/providers"];
const ACCOUNTS = ["/api/v1/admin/integrations/accounts"];

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return Object.keys(err.fields).length ? "Please fix the highlighted fields." : err.message;
  return err instanceof Error ? err.message : "Something went wrong.";
}

type Editing = { provider: adminApi.IntegrationProvider; account?: adminApi.IntegrationAccount } | null;

export function IntegrationsScreen() {
  const providers = useQuery({ queryKey: PROVIDERS, queryFn: async ({ signal }) => (await adminApi.integrationsProvidersList({ signal })).data });
  const accounts = useQuery({ queryKey: ACCOUNTS, queryFn: async ({ signal }) => (await adminApi.integrationsAccountsList(undefined, { signal })).data });
  const [editing, setEditing] = useState<Editing>(null);

  const byCode = new Map((providers.data ?? []).map((p) => [p.code, p]));

  return (
    <div className="grid gap-6">
      <PageHeader
        title="Integrations"
        description="Connect your own courier, WhatsApp and payout accounts. Keys are encrypted, never shown again, and each connection is tested before it is used."
      />

      {editing ? (
        <AccountEditor key={editing.account?.id ?? editing.provider.code} {...editing} onClose={() => setEditing(null)} onSaved={(a) => setEditing({ provider: editing.provider, account: a })} />
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Connected accounts</CardTitle>
        </CardHeader>
        <CardContent>
          {accounts.isLoading ? <p className="text-sm text-muted-foreground">Loading…</p> : null}
          {accounts.data && accounts.data.length === 0 ? <EmptyState>No accounts connected yet.</EmptyState> : null}
          {accounts.data && accounts.data.length > 0 ? (
            <Table>
              <THead>
                <tr>
                  <TH>Name</TH>
                  <TH>Service</TH>
                  <TH>Owner</TH>
                  <TH>Mode</TH>
                  <TH>Status</TH>
                  <TH>Last test</TH>
                  <TH />
                </tr>
              </THead>
              <tbody>
                {accounts.data.map((a) => {
                  const badge = statusBadge(a.status);
                  const p = byCode.get(a.provider);
                  return (
                    <tr key={a.id} className="border-t border-border">
                      <TD className="font-medium">{a.label}</TD>
                      <TD>{a.provider_name}</TD>
                      <TD>{a.seller ? `Seller: ${a.seller_name}` : "Store"}</TD>
                      <TD>{a.mode === "test" ? "Test" : "Live"}</TD>
                      <TD><Badge tone={badge.tone}>{badge.label}</Badge></TD>
                      <TD className="text-muted-foreground">
                        {a.last_checked_at ? `${formatDateTime(a.last_checked_at)}: ${a.last_check_ok ? "passed" : "failed"}` : "Never"}
                      </TD>
                      <TD className="text-right">
                        {p ? (
                          <Button size="sm" variant="outline" onClick={() => setEditing({ provider: p, account: a })}>
                            Manage
                          </Button>
                        ) : (
                          <span className="text-xs text-muted-foreground">Module off</span>
                        )}
                      </TD>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          ) : null}
        </CardContent>
      </Card>

      {(providers.data ?? []).some((p) => p.kind === "courier") ? <CourierSettingsCard /> : null}
      {(providers.data ?? []).some((p) => p.kind === "messaging") && accounts.data ? <WhatsAppSettingsCard accounts={accounts.data} /> : null}

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Connect a service</CardTitle>
          <CardDescription>Services appear here when their module is turned on in Modules.</CardDescription>
        </CardHeader>
        <CardContent>
          {providers.data && providers.data.length === 0 ? (
            <EmptyState>No services are available yet. Turn on the courier, WhatsApp or marketplace module to connect one.</EmptyState>
          ) : null}
          <div className="grid gap-3 md:grid-cols-2">
            {(providers.data ?? []).map((p) => (
              <div key={p.code} className="grid gap-2 rounded-lg border border-border p-4">
                <div className="flex items-center gap-2">
                  <span className="font-medium">{p.name}</span>
                  <Badge tone="info">{KIND_LABEL[p.kind]}</Badge>
                </div>
                <p className="text-sm text-muted-foreground">{p.description}</p>
                <div className="flex flex-wrap items-center gap-3">
                  <Button size="sm" onClick={() => setEditing({ provider: p })}>Connect {p.name}</Button>
                  <a className="text-sm underline" href={p.docs_url} target="_blank" rel="noreferrer">
                    Provider docs
                  </a>
                </div>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function FieldInput({
  field,
  prefix,
  value,
  error,
  hint,
  onChange,
}: {
  field: adminApi.IntegrationField;
  prefix: string;
  value: string;
  error?: string;
  hint?: string;
  onChange: (v: string) => void;
}) {
  const id = `${prefix}-${field.name}`;
  const label = field.required ? field.label : `${field.label} (optional)`;
  if (field.kind === "boolean") {
    return (
      <label className="flex items-center gap-2 self-end text-sm">
        <input id={id} type="checkbox" checked={value === "true"} onChange={(e) => onChange(String(e.target.checked))} /> {field.label}
      </label>
    );
  }
  if (field.kind === "choice") {
    return (
      <Field label={label} htmlFor={id} error={error} hint={hint || field.help}>
        <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
          {field.required ? null : <option value="">Not set</option>}
          {field.choices.map(([code, text]) => (
            <option key={code} value={code}>{text}</option>
          ))}
        </Select>
      </Field>
    );
  }
  return (
    <FormField
      label={label}
      name={id}
      type={field.secret ? "password" : field.kind === "number" ? "number" : "text"}
      autoComplete={field.secret ? "new-password" : "off"}
      value={value}
      error={error}
      hint={hint || field.help}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

function AccountEditor({
  provider,
  account,
  onClose,
  onSaved,
}: {
  provider: adminApi.IntegrationProvider;
  account?: adminApi.IntegrationAccount;
  onClose: () => void;
  onSaved: (a: adminApi.IntegrationAccount) => void;
}) {
  const qc = useQueryClient();
  const [form, setForm] = useState<FormState>(() => initialForm(provider, account));
  const [showCalls, setShowCalls] = useState(false);
  const refresh = (a: adminApi.IntegrationAccount) => {
    void qc.invalidateQueries({ queryKey: ACCOUNTS });
    onSaved(a);
  };

  const save = useMutation({
    mutationFn: async () => {
      const body = toPayload(provider, form, account);
      return account
        ? (await adminApi.integrationsAccountsPartialUpdate(account.id, body)).data
        : (await adminApi.integrationsAccountsCreate(body)).data;
    },
    onSuccess: refresh,
  });
  const test = useMutation({
    mutationFn: async (id: string) => (await adminApi.integrationsAccountsTestCreate(id)).data,
    onSuccess: refresh,
  });
  const toggle = useMutation({
    mutationFn: async (enabled: boolean) => (await adminApi.integrationsAccountsPartialUpdate(account!.id, { enabled })).data,
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: async () => adminApi.integrationsAccountsDestroy(account!.id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ACCOUNTS });
      onClose();
    },
  });
  const calls = useQuery({
    queryKey: ["/api/v1/admin/integrations/accounts", account?.id, "calls"],
    queryFn: async ({ signal }) => (await adminApi.integrationsAccountsCallsList(account!.id, { signal })).data,
    enabled: Boolean(account && showCalls),
  });

  const errs = save.error instanceof ApiError ? errorMap(save.error.fields) : {};
  const busy = save.isPending || test.isPending || toggle.isPending || remove.isPending;
  const badge = account ? statusBadge(account.status) : null;
  const setCred = (name: string, v: string) => setForm((f) => ({ ...f, credentials: { ...f.credentials, [name]: v } }));
  const setOpt = (name: string, v: string) => setForm((f) => ({ ...f, settings: { ...f.settings, [name]: v } }));

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          {account ? account.label : `Connect ${provider.name}`}
          {badge ? <Badge tone={badge.tone}>{badge.label}</Badge> : null}
        </CardTitle>
        <CardDescription>{provider.description}</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          {account?.seller ? <Alert>This account belongs to the seller {account.seller_name}.</Alert> : null}
          {account?.credentials_unreadable ? <Alert variant="destructive">The saved keys cannot be read any more. Enter them again.</Alert> : null}
          {account?.last_checked_at ? (
            <Alert variant={account.last_check_ok ? "success" : "destructive"}>
              Last test {formatDateTime(account.last_checked_at)}: {account.last_check_message}
            </Alert>
          ) : null}
          {save.error ? <Alert variant="destructive">{errText(save.error)}</Alert> : null}
          {test.error ? <Alert variant="destructive">{errText(test.error)}</Alert> : null}
          {toggle.error ? <Alert variant="destructive">{errText(toggle.error)}</Alert> : null}
          {remove.error ? <Alert variant="destructive">{errText(remove.error)}</Alert> : null}

          <div className="grid items-start gap-4 md:grid-cols-3">
            <FormField label="Name" name="integration-label" value={form.label} error={errs.label} onChange={(e) => setForm((f) => ({ ...f, label: e.target.value }))} />
            {provider.modes.length > 1 ? (
              <Field label="Mode" htmlFor="integration-mode" error={errs.mode} hint="Test uses the provider's sandbox.">
                <Select id="integration-mode" value={form.mode} onChange={(e) => setForm((f) => ({ ...f, mode: e.target.value }))}>
                  {provider.modes.map((m) => (
                    <option key={m} value={m}>{m === "test" ? "Test (sandbox)" : "Live"}</option>
                  ))}
                </Select>
              </Field>
            ) : null}
          </div>

          <fieldset className="grid gap-2">
            <legend className="mb-2 text-sm font-medium">Keys</legend>
            <div className="grid items-start gap-4 md:grid-cols-3">
              {provider.credentials.map((f) => (
                <FieldInput
                  key={f.name}
                  field={f}
                  prefix="credential"
                  value={form.credentials[f.name] ?? ""}
                  error={errs[`credentials.${f.name}`]}
                  hint={f.secret ? secretHint(account, f.name, f.help) : undefined}
                  onChange={(v) => setCred(f.name, v)}
                />
              ))}
            </div>
          </fieldset>

          {provider.settings.length ? (
            <fieldset className="grid gap-2">
              <legend className="mb-2 text-sm font-medium">Settings</legend>
              <div className="grid items-start gap-4 md:grid-cols-3">
                {provider.settings.map((f) => (
                  <FieldInput
                    key={f.name}
                    field={f}
                    prefix="setting"
                    value={form.settings[f.name] ?? ""}
                    error={errs[`settings.${f.name}`]}
                    onChange={(v) => setOpt(f.name, v)}
                  />
                ))}
              </div>
            </fieldset>
          ) : null}

          {provider.setup_notes.length ? (
            <ul className="list-disc space-y-1 pl-5 text-xs text-muted-foreground">
              {provider.setup_notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          ) : null}

          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={busy}>{account ? "Save changes" : "Save account"}</Button>
            {account ? (
              <>
                <Button type="button" variant="outline" disabled={busy} onClick={() => test.mutate(account.id)}>
                  {test.isPending ? "Testing…" : "Test connection"}
                </Button>
                {account.status === "active" || account.status === "error" ? (
                  <Button type="button" variant="outline" disabled={busy} onClick={() => toggle.mutate(false)}>Disable</Button>
                ) : (
                  <Button type="button" variant="outline" disabled={busy || !account.last_check_ok} onClick={() => toggle.mutate(true)}>
                    Enable
                  </Button>
                )}
                <Button
                  type="button"
                  variant="destructive"
                  disabled={busy}
                  onClick={() => {
                    if (window.confirm(`Delete ${account.label}? Its saved keys are removed.`)) remove.mutate();
                  }}
                >
                  Delete
                </Button>
              </>
            ) : null}
            <Button type="button" variant="ghost" onClick={onClose}>Close</Button>
          </div>
          {account && !account.last_check_ok && account.status !== "active" ? (
            <p className="text-xs text-muted-foreground">Save the keys, then test the connection. The account can be enabled once a test passes.</p>
          ) : null}
        </form>

        {account && provider.kind === "courier" && !account.seller ? <CallbackToken account={account} /> : null}
        {account && provider.kind === "courier" && account.last_check_ok ? <RatesCheck account={account} /> : null}

        {account ? (
          <div className="mt-6 grid gap-2">
            <Button type="button" variant="ghost" size="sm" className="justify-self-start" onClick={() => setShowCalls((s) => !s)}>
              {showCalls ? "Hide recent calls" : "Show recent calls"}
            </Button>
            {showCalls && calls.data ? (
              calls.data.length ? (
                <Table>
                  <THead>
                    <tr>
                      <TH>Time</TH>
                      <TH>Call</TH>
                      <TH>Result</TH>
                      <TH>Duration</TH>
                    </tr>
                  </THead>
                  <tbody>
                    {calls.data.map((c) => (
                      <tr key={c.id} className="border-t border-border">
                        <TD>{formatDateTime(c.created_at)}</TD>
                        <TD className="font-mono text-xs">{c.method} {c.path}</TD>
                        <TD>{c.ok ? <Badge tone="success">{c.status_code}</Badge> : <span className="text-red-700">{c.status_code ?? "No answer"} {c.error}</span>}</TD>
                        <TD>{c.duration_ms} ms</TD>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              ) : (
                <p className="text-sm text-muted-foreground">No calls yet.</p>
              )
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function RatesCheck({ account }: { account: adminApi.IntegrationAccount }) {
  const [form, setForm] = useState<RatesForm>(emptyRates);
  const rates = useMutation({
    mutationFn: async () => (await adminApi.integrationsAccountsRatesCreate(account.id, ratesPayload(form))).data,
  });
  const errs = rates.error instanceof ApiError ? errorMap(rates.error.fields) : {};
  return (
    <section className="mt-6 grid gap-3 rounded-lg border border-border p-4" aria-labelledby="rates-title">
      <div>
        <h3 id="rates-title" className="text-sm font-medium">Check rates</h3>
        <p className="text-xs text-muted-foreground">
          Live courier rates from your pickup location. Checking is free and books nothing. Leave the weight empty to use the default parcel.
        </p>
      </div>
      <form className="grid items-start gap-3 md:grid-cols-4" onSubmit={(e) => { e.preventDefault(); rates.mutate(); }}>
        <FormField label="Deliver to PIN code" name="rates-pin" inputMode="numeric" value={form.delivery_postcode} error={errs.delivery_postcode} onChange={(e) => setForm((f) => ({ ...f, delivery_postcode: e.target.value }))} />
        <FormField label="Weight (g)" name="rates-weight" inputMode="numeric" value={form.weight_g} error={errs.weight_g} onChange={(e) => setForm((f) => ({ ...f, weight_g: e.target.value }))} />
        <FormField label="Parcel value (₹)" name="rates-value" inputMode="decimal" value={form.value} error={errs.value} onChange={(e) => setForm((f) => ({ ...f, value: e.target.value }))} />
        <label className="flex items-center gap-2 self-center text-sm">
          <input type="checkbox" checked={form.cod} onChange={(e) => setForm((f) => ({ ...f, cod: e.target.checked }))} /> Cash on delivery
        </label>
        <Button type="submit" variant="outline" className="justify-self-start" disabled={rates.isPending}>
          {rates.isPending ? "Checking…" : "Check rates"}
        </Button>
      </form>
      {rates.error && !Object.keys(errs).length ? <Alert variant="destructive">{errText(rates.error)}</Alert> : null}
      {rates.data ? (
        rates.data.length ? (
          <Table>
            <THead>
              <tr>
                <TH>Courier</TH>
                <TH>Charge</TH>
                <TH>COD charge</TH>
                <TH>Delivery</TH>
              </tr>
            </THead>
            <tbody>
              {rates.data.map((r) => (
                <tr key={r.code} className="border-t border-border">
                  <TD>{r.name}</TD>
                  <TD>₹{r.charge}</TD>
                  <TD>₹{r.cod_charge}</TD>
                  <TD>{deliveryText(r)}</TD>
                </tr>
              ))}
            </tbody>
          </Table>
        ) : (
          <p className="text-sm text-muted-foreground">No courier serves this PIN code for this parcel.</p>
        )
      ) : null}
    </section>
  );
}
