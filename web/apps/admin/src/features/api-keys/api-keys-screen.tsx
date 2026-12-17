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
import { useState, useSyncExternalStore } from "react";

import { formatDateTime } from "@/lib/format";

import { apiBase, EXPIRY_OPTIONS, keyBadge, scopeSummary } from "./model";

const KEYS = ["/api/v1/admin/api-keys"];
const noSubscribe = () => () => {};

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return Object.keys(err.fields).length ? "Please fix the highlighted fields." : err.message;
  return err instanceof Error ? err.message : "Something went wrong.";
}

export function ApiKeysScreen() {
  const scopes = useQuery({ queryKey: ["/api/v1/admin/api-keys/scopes"], queryFn: async ({ signal }) => (await adminApi.apiKeysScopesList({ signal })).data, retry: false });
  const origin = useSyncExternalStore(noSubscribe, () => window.location.origin, () => "");
  const urls = apiBase(origin);
  const header = (
    <PageHeader
      title="API keys"
      description="Let your own systems (ERP, warehouse, accounting) read and update products, stock, orders and customers. Each key only does what its scopes allow, and never more than the person who created it."
    />
  );
  if (scopes.error instanceof ApiError && scopes.error.status === 404) {
    return (
      <div className="grid gap-6">
        {header}
        <EmptyState>The public API is off. Turn on the Public API module in Modules to create keys.</EmptyState>
      </div>
    );
  }
  return (
    <div className="grid gap-6">
      {header}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">How to call it</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-2 text-sm">
          <p>
            Address: <code className="rounded bg-muted px-1 font-mono text-xs">{urls.base}</code>
          </p>
          <p>
            Send <code className="rounded bg-muted px-1 font-mono text-xs">Authorization: Bearer &lt;API key&gt;</code>. Up to 120 requests per minute per key. Refunds, cancellations and payments are not available through the API.
          </p>
          <p>
            <a className="underline" href={urls.docs} target="_blank" rel="noreferrer">Open the API documentation</a>
          </p>
        </CardContent>
      </Card>
      {scopes.data ? <Keys scopes={scopes.data} /> : <p className="text-sm text-muted-foreground">Loading…</p>}
    </div>
  );
}

function Keys({ scopes }: { scopes: adminApi.ApiScope[] }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: KEYS, queryFn: async ({ signal }) => (await adminApi.apiKeysList({ signal })).data });
  const [name, setName] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);
  const [expiry, setExpiry] = useState<string>("");
  const [shown, setShown] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: async () =>
      (
        await adminApi.apiKeysCreate({
          name,
          scopes: chosen,
          expires_in_days: expiry ? Number(expiry) : null,
        })
      ).data,
    onSuccess: (d) => {
      setShown(d.key);
      setName("");
      setChosen([]);
      void qc.invalidateQueries({ queryKey: KEYS });
    },
  });
  const revoke = useMutation({
    mutationFn: async (id: string) => (await adminApi.apiKeysRevokeCreate(id)).data,
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEYS }),
  });
  const errs = create.error instanceof ApiError ? create.error.fields : {};

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Keys</CardTitle>
        <CardDescription>Create one key per system, so you can revoke one without touching the others.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {shown ? (
          <Alert variant="success">
            <p className="font-medium">Your new API key (shown only now; store it in the other system):</p>
            <code className="mt-1 block break-all rounded bg-background p-2 font-mono text-xs" data-testid="api-key-secret">{shown}</code>
            <Button type="button" size="sm" variant="outline" className="mt-2" onClick={() => setShown(null)}>I have saved it</Button>
          </Alert>
        ) : null}
        {revoke.error ? <Alert variant="destructive">{errText(revoke.error)}</Alert> : null}

        {list.data && list.data.length ? (
          <Table>
            <THead>
              <tr>
                <TH>Name</TH>
                <TH>Key</TH>
                <TH>Scopes</TH>
                <TH>Last used</TH>
                <TH>Expires</TH>
                <TH>Status</TH>
                <TH />
              </tr>
            </THead>
            <tbody>
              {list.data.map((k) => {
                const badge = keyBadge(k.status);
                return (
                  <tr key={k.id} className="border-t border-border align-top">
                    <TD>
                      <div className="font-medium">{k.name}</div>
                      <div className="text-xs text-muted-foreground">by {k.created_by}</div>
                    </TD>
                    <TD className="font-mono text-xs">{k.prefix}_…</TD>
                    <TD className="text-xs">{scopeSummary(k.scopes)}</TD>
                    <TD className="whitespace-nowrap text-xs">{k.last_used_at ? formatDateTime(k.last_used_at) : "Never"}</TD>
                    <TD className="whitespace-nowrap text-xs">{k.expires_at ? formatDateTime(k.expires_at) : "Never"}</TD>
                    <TD><Badge tone={badge.tone}>{badge.label}</Badge></TD>
                    <TD className="text-right">
                      {k.status === "active" ? (
                        <Button
                          size="sm"
                          variant="destructive"
                          disabled={revoke.isPending}
                          onClick={() => {
                            if (window.confirm(`Revoke "${k.name}"? Systems using it stop working at once.`)) revoke.mutate(k.id);
                          }}
                        >
                          Revoke
                        </Button>
                      ) : null}
                    </TD>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        ) : list.data ? (
          <EmptyState>No API keys yet.</EmptyState>
        ) : null}

        <form className="grid gap-3 rounded-lg border border-border p-4" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
          <p className="text-sm font-medium">Create a key</p>
          {create.error && !Object.keys(errs).length ? <Alert variant="destructive">{errText(create.error)}</Alert> : null}
          <div className="grid items-start gap-3 md:grid-cols-2">
            <FormField label="Name" name="api-key-name" placeholder="e.g. Warehouse sync" value={name} error={errs.name?.join(" ")} onChange={(e) => setName(e.target.value)} />
            <Field label="Expires" htmlFor="api-key-expiry" error={errs.expires_in_days?.join(" ")}>
              <Select id="api-key-expiry" value={expiry} onChange={(e) => setExpiry(e.target.value)}>
                {EXPIRY_OPTIONS.map((o) => (
                  <option key={o.label} value={o.days ?? ""}>{o.label}</option>
                ))}
              </Select>
            </Field>
          </div>
          <fieldset>
            <legend className="mb-2 text-sm">Scopes</legend>
            <div className="grid gap-1 md:grid-cols-2">
              {scopes.map((s) => (
                <label key={s.scope} className={`flex items-start gap-2 text-sm ${s.allowed ? "" : "opacity-60"}`}>
                  <input
                    type="checkbox"
                    className="mt-1"
                    disabled={!s.allowed}
                    checked={chosen.includes(s.scope)}
                    onChange={() => setChosen((c) => (c.includes(s.scope) ? c.filter((x) => x !== s.scope) : [...c, s.scope]))}
                  />
                  <span>
                    <span className="font-mono text-xs">{s.scope}</span>
                    <span className="block text-xs text-muted-foreground">{s.description}{s.allowed ? "" : " (you do not have this permission)"}</span>
                  </span>
                </label>
              ))}
            </div>
            {errs.scopes ? <p className="mt-1 text-sm text-destructive">{errs.scopes.join(" ")}</p> : null}
          </fieldset>
          <Button type="submit" className="justify-self-start" disabled={create.isPending}>Create key</Button>
        </form>
      </CardContent>
    </Card>
  );
}
