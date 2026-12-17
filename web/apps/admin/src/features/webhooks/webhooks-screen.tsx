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

import { formatDateTime } from "@/lib/format";

import { deliveryBadge, resultText, toggleEvent, VERIFY_NODE, VERIFY_PYTHON } from "./model";

const ENDPOINTS = ["/api/v1/admin/webhooks/endpoints"];
const DELIVERIES = ["/api/v1/admin/webhooks/deliveries"];

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return Object.keys(err.fields).length ? Object.values(err.fields).flat().join(" ") : err.message;
  return err instanceof Error ? err.message : "Something went wrong.";
}

export function WebhooksScreen() {
  const types = useQuery({ queryKey: ["/api/v1/admin/webhooks/events"], queryFn: async ({ signal }) => (await adminApi.webhooksEventsList({ signal })).data, retry: false });
  const header = (
    <PageHeader
      title="Webhooks"
      description="Send your store's events (orders, refunds, products, low stock) to your own systems. Every call is signed, retried for about two days if it fails, and logged."
    />
  );
  if (types.error instanceof ApiError && types.error.status === 404) {
    return (
      <div className="grid gap-6">
        {header}
        <EmptyState>Webhooks are off. Turn on the Webhooks module in Modules to use them.</EmptyState>
      </div>
    );
  }
  return (
    <div className="grid gap-6">
      {header}
      {types.data ? <Endpoints types={types.data} /> : <p className="text-sm text-muted-foreground">Loading…</p>}
      {types.data ? <Deliveries types={types.data} /> : null}
      <SignatureHelp />
    </div>
  );
}

function SecretNotice({ secret, onDone }: { secret: string; onDone: () => void }) {
  return (
    <Alert variant="success">
      <p className="font-medium">Signing secret (shown only now; copy it to your server):</p>
      <code className="mt-1 block break-all rounded bg-background p-2 font-mono text-xs" data-testid="webhook-secret">{secret}</code>
      <Button type="button" size="sm" variant="outline" className="mt-2" onClick={onDone}>I have saved it</Button>
    </Alert>
  );
}

function Endpoints({ types }: { types: adminApi.WebhookEventType[] }) {
  const qc = useQueryClient();
  const all = types.map((t) => t.type);
  const list = useQuery({ queryKey: ENDPOINTS, queryFn: async ({ signal }) => (await adminApi.webhooksEndpointsList({ signal })).data });
  const [url, setUrl] = useState("");
  const [description, setDescription] = useState("");
  const [events, setEvents] = useState<string[]>(all);
  const [secret, setSecret] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<adminApi.WebhookDeliveryDetail | null>(null);
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ENDPOINTS });
    void qc.invalidateQueries({ queryKey: DELIVERIES });
  };

  const create = useMutation({
    mutationFn: async () => (await adminApi.webhooksEndpointsCreate({ url, description, events })).data,
    onSuccess: (d) => {
      setSecret(d.secret);
      setUrl("");
      setDescription("");
      refresh();
    },
  });
  const rotate = useMutation({
    mutationFn: async (id: string) => (await adminApi.webhooksEndpointsRotateSecretCreate(id)).data,
    onSuccess: (d) => setSecret(d.secret),
  });
  const test = useMutation({
    mutationFn: async (id: string) => (await adminApi.webhooksEndpointsTestCreate(id)).data,
    onSuccess: (d) => {
      setTestResult(d);
      refresh();
    },
  });
  const toggle = useMutation({
    mutationFn: async ({ id, is_active }: { id: string; is_active: boolean }) => (await adminApi.webhooksEndpointsPartialUpdate(id, { is_active })).data,
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: async (id: string) => adminApi.webhooksEndpointsDestroy(id),
    onSuccess: refresh,
  });
  const fieldErr = create.error instanceof ApiError ? create.error.fields : {};
  const busy = rotate.isPending || test.isPending || toggle.isPending || remove.isPending;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Endpoints</CardTitle>
        <CardDescription>Each endpoint receives the events you choose as an HTTPS POST with a JSON body.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {secret ? <SecretNotice secret={secret} onDone={() => setSecret(null)} /> : null}
        {testResult ? (
          <Alert variant={testResult.status === "succeeded" ? "success" : "destructive"}>
            Test event: {testResult.status === "succeeded" ? "delivered" : "failed"} ({resultText(testResult)}).
          </Alert>
        ) : null}
        {[rotate.error, test.error, toggle.error, remove.error].some(Boolean) ? (
          <Alert variant="destructive">{errText(rotate.error || test.error || toggle.error || remove.error)}</Alert>
        ) : null}

        {list.data && list.data.length ? (
          <Table>
            <THead>
              <tr>
                <TH>Address</TH>
                <TH>Events</TH>
                <TH>Status</TH>
                <TH />
              </tr>
            </THead>
            <tbody>
              {list.data.map((e) => (
                <tr key={e.id} className="border-t border-border align-top">
                  <TD>
                    <div className="break-all font-mono text-xs">{e.url}</div>
                    {e.description ? <div className="text-xs text-muted-foreground">{e.description}</div> : null}
                  </TD>
                  <TD className="text-xs">{e.events.length === all.length ? "All events" : e.events.join(", ")}</TD>
                  <TD>
                    {e.is_active ? <Badge tone="success">Active</Badge> : <Badge tone="danger">Disabled</Badge>}
                    {e.disabled_reason ? <div className="mt-1 text-xs text-muted-foreground">{e.disabled_reason}</div> : null}
                    {e.is_active && e.consecutive_failures ? <div className="mt-1 text-xs text-amber-700">{e.consecutive_failures} failed attempts in a row</div> : null}
                  </TD>
                  <TD>
                    <div className="flex flex-wrap justify-end gap-2">
                      <Button size="sm" variant="outline" disabled={busy || !e.is_active} onClick={() => test.mutate(e.id)}>Send test</Button>
                      <Button size="sm" variant="outline" disabled={busy} onClick={() => rotate.mutate(e.id)}>New secret</Button>
                      <Button size="sm" variant="outline" disabled={busy} onClick={() => toggle.mutate({ id: e.id, is_active: !e.is_active })}>
                        {e.is_active ? "Disable" : "Enable"}
                      </Button>
                      <Button
                        size="sm"
                        variant="destructive"
                        disabled={busy}
                        onClick={() => {
                          if (window.confirm(`Delete the endpoint ${e.url}? Its delivery log is removed too.`)) remove.mutate(e.id);
                        }}
                      >
                        Delete
                      </Button>
                    </div>
                  </TD>
                </tr>
              ))}
            </tbody>
          </Table>
        ) : list.data ? (
          <EmptyState>No endpoints yet.</EmptyState>
        ) : null}

        <form className="grid gap-3 rounded-lg border border-border p-4" onSubmit={(ev) => { ev.preventDefault(); create.mutate(); }}>
          <p className="text-sm font-medium">Add an endpoint</p>
          {create.error && !Object.keys(fieldErr).length ? <Alert variant="destructive">{errText(create.error)}</Alert> : null}
          <div className="grid items-start gap-3 md:grid-cols-2">
            <FormField label="Endpoint address" name="webhook-url" placeholder="https://example.com/webhooks/store" value={url} error={fieldErr.url?.join(" ")} onChange={(ev) => setUrl(ev.target.value)} />
            <FormField label="Description (optional)" name="webhook-description" value={description} onChange={(ev) => setDescription(ev.target.value)} />
          </div>
          <fieldset>
            <legend className="mb-2 text-sm">Events</legend>
            <div className="grid gap-1 md:grid-cols-2">
              {types.map((t) => (
                <label key={t.type} className="flex items-start gap-2 text-sm">
                  <input type="checkbox" className="mt-1" checked={events.includes(t.type)} onChange={() => setEvents((s) => toggleEvent(all, s, t.type))} />
                  <span>
                    <span className="font-mono text-xs">{t.type}</span>
                    <span className="block text-xs text-muted-foreground">{t.description}</span>
                  </span>
                </label>
              ))}
            </div>
            {fieldErr.events ? <p className="mt-1 text-sm text-destructive">{fieldErr.events.join(" ")}</p> : null}
          </fieldset>
          <Button type="submit" className="justify-self-start" disabled={create.isPending}>Add endpoint</Button>
        </form>
      </CardContent>
    </Card>
  );
}

function Deliveries({ types }: { types: adminApi.WebhookEventType[] }) {
  const qc = useQueryClient();
  const [status, setStatus] = useState<"" | adminApi.WebhooksDeliveriesListStatus>("");
  const [event, setEvent] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const params = { ...(status ? { status } : {}), ...(event ? { event } : {}) };
  const list = useQuery({
    queryKey: [...DELIVERIES, params],
    queryFn: async ({ signal }) => (await adminApi.webhooksDeliveriesList(params, { signal })).data,
  });
  const detail = useQuery({
    queryKey: [...DELIVERIES, "detail", open],
    queryFn: async ({ signal }) => (await adminApi.webhooksDeliveriesRetrieve(open!, { signal })).data,
    enabled: Boolean(open),
  });
  const resend = useMutation({
    mutationFn: async (id: string) => (await adminApi.webhooksDeliveriesResendCreate(id)).data,
    onSuccess: () => void qc.invalidateQueries({ queryKey: DELIVERIES }),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Delivery log</CardTitle>
        <CardDescription>The last 200 deliveries. Logs are kept for 30 days.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <div className="flex flex-wrap gap-3">
          <Field label="Status" htmlFor="delivery-status">
            <Select id="delivery-status" value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
              <option value="">All</option>
              <option value="pending">Pending or retrying</option>
              <option value="succeeded">Delivered</option>
              <option value="gave_up">Gave up</option>
            </Select>
          </Field>
          <Field label="Event" htmlFor="delivery-event">
            <Select id="delivery-event" value={event} onChange={(e) => setEvent(e.target.value)}>
              <option value="">All</option>
              <option value="ping">ping (test)</option>
              {types.map((t) => (
                <option key={t.type} value={t.type}>{t.type}</option>
              ))}
            </Select>
          </Field>
          <Button type="button" variant="outline" className="self-end" onClick={() => void list.refetch()}>Refresh</Button>
        </div>
        {resend.error ? <Alert variant="destructive">{errText(resend.error)}</Alert> : null}
        {resend.isSuccess ? <Alert variant="success">Queued to be sent again with the same event id.</Alert> : null}
        {list.data && list.data.length ? (
          <Table>
            <THead>
              <tr>
                <TH>Time</TH>
                <TH>Event</TH>
                <TH>Endpoint</TH>
                <TH>Status</TH>
                <TH>Result</TH>
                <TH />
              </tr>
            </THead>
            <tbody>
              {list.data.map((d) => {
                const badge = deliveryBadge(d);
                return (
                  <tr key={d.id} className="border-t border-border align-top">
                    <TD className="whitespace-nowrap">{formatDateTime(d.created_at)}</TD>
                    <TD className="font-mono text-xs">{d.event_type}</TD>
                    <TD className="max-w-48 break-all text-xs">{d.endpoint_url}</TD>
                    <TD>
                      <Badge tone={badge.tone}>{badge.label}</Badge>
                      {d.status === "pending" && d.next_attempt_at ? <div className="mt-1 text-xs text-muted-foreground">Next try {formatDateTime(d.next_attempt_at)}</div> : null}
                    </TD>
                    <TD className="text-xs">{resultText(d)}</TD>
                    <TD>
                      <div className="flex justify-end gap-2">
                        <Button size="sm" variant="ghost" onClick={() => setOpen(open === d.id ? null : d.id)}>{open === d.id ? "Hide" : "Details"}</Button>
                        <Button size="sm" variant="outline" disabled={resend.isPending} onClick={() => resend.mutate(d.id)}>Resend</Button>
                      </div>
                    </TD>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        ) : list.data ? (
          <EmptyState>No deliveries yet.</EmptyState>
        ) : null}
        {open && detail.data ? (
          <div className="grid gap-2 rounded-lg border border-border p-4 text-sm">
            <p>
              Event id <span className="font-mono text-xs">{detail.data.event_id}</span>, {detail.data.attempts} attempt(s).
            </p>
            {detail.data.response_excerpt ? (
              <p>
                Response: <span className="font-mono text-xs">{detail.data.response_excerpt}</span>
              </p>
            ) : null}
            <pre className="max-h-80 overflow-auto rounded bg-muted p-3 text-xs">{JSON.stringify(detail.data.payload, null, 2)}</pre>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function SignatureHelp() {
  const [show, setShow] = useState(false);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Checking signatures</CardTitle>
        <CardDescription>
          Each call carries <code>X-Commerce-Signature: t=…,v1=…</code>, an HMAC-SHA256 of <code>t.body</code> with the endpoint&apos;s secret. Reject old timestamps, and skip an <code>X-Commerce-Event-Id</code> you have already handled (a resend keeps the same id).
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        <Button type="button" variant="outline" size="sm" className="justify-self-start" onClick={() => setShow((s) => !s)}>
          {show ? "Hide examples" : "Show examples"}
        </Button>
        {show ? (
          <>
            <p className="text-sm font-medium">Node.js</p>
            <pre className="overflow-auto rounded bg-muted p-3 text-xs">{VERIFY_NODE}</pre>
            <p className="text-sm font-medium">Python</p>
            <pre className="overflow-auto rounded bg-muted p-3 text-xs">{VERIFY_PYTHON}</pre>
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
