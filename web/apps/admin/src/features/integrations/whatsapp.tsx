"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Field, Input, Select, Table, TD, TH, THead } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { formatDateTime } from "@/lib/format";

import { applyTemplate, eventProblems, eventsForm, type EventsForm, eventsPayload, messageTone, templateKey } from "./whatsapp-model";

const SETTINGS = ["/api/v1/admin/integrations/whatsapp"];
const MESSAGES = ["/api/v1/admin/integrations/whatsapp/messages"];

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? `${f[0]}: ${f[1].join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

/** Integrations page: which account sends, the template for each order event, Meta's webhook. */
export function WhatsAppSettingsCard({ accounts }: { accounts: adminApi.IntegrationAccount[] }) {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: SETTINGS, queryFn: async ({ signal }) => (await adminApi.integrationsWhatsappRetrieve({ signal })).data });
  const [saved, setSaved] = useState(false);
  if (!settings.data) return null;
  const mine = accounts.filter((a) => a.provider === "whatsapp_cloud" && !a.seller);
  return (
    <WhatsAppForm key={JSON.stringify(settings.data)} initial={settings.data} accounts={mine} saved={saved}
      onChange={() => setSaved(false)} onSaved={(d) => { setSaved(true); qc.setQueryData(SETTINGS, d); }} />
  );
}

function WhatsAppForm({ initial, accounts, saved, onChange, onSaved }: {
  initial: adminApi.WhatsAppSettings;
  accounts: adminApi.IntegrationAccount[];
  saved: boolean;
  onChange: () => void;
  onSaved: (d: adminApi.WhatsAppSettings) => void;
}) {
  const [account, setAccount] = useState(initial.account ?? "");
  const [offer, setOffer] = useState(initial.offer_at_checkout);
  const [events, setRaw] = useState<EventsForm>(() => eventsForm(initial.events));
  const [showToken, setShowToken] = useState(false);
  const setEvents = (u: (e: EventsForm) => EventsForm) => { onChange(); setRaw(u); };
  const templates = useMutation({ mutationFn: async () => (await adminApi.integrationsWhatsappTemplatesList()).data });
  const problems = eventProblems(events, templates.data);
  const save = useMutation({
    mutationFn: async () => (await adminApi.integrationsWhatsappPartialUpdate({ account: account || null, offer_at_checkout: offer, events: eventsPayload(events) })).data,
    onSuccess: onSaved,
  });
  const labels = Object.fromEntries(initial.param_choices.map((c) => [c.code, c.label]));
  const set = (code: string, patch: Partial<EventsForm[string]>) => setEvents((e) => ({ ...e, [code]: { ...e[code]!, ...patch } }));
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">WhatsApp order updates</CardTitle>
        <CardDescription>Messages go only to customers who tick &ldquo;order updates on WhatsApp&rdquo; at checkout or in their account, using templates Meta approved.</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="grid gap-4" aria-label="WhatsApp order updates" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          {save.error ? <Alert variant="destructive">{errText(save.error)}</Alert> : null}
          {saved && !save.error ? <Alert variant="success">WhatsApp settings saved.</Alert> : null}
          {initial.account && !initial.account_ready ? <Alert>The chosen account is not enabled (or needs attention), so nothing is sent. Test and enable it above.</Alert> : null}
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Send from" htmlFor="wa-account" hint={accounts.length ? undefined : "Connect your WhatsApp account above first."}>
              <select id="wa-account" className="h-10 rounded-md border border-input bg-background px-3 text-sm" value={account} onChange={(e) => { onChange(); setAccount(e.target.value); }}>
                <option value="">None (off)</option>
                {accounts.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
              </select>
            </Field>
            <label className="flex items-center gap-2 self-end text-sm">
              <input type="checkbox" checked={offer} onChange={(e) => { onChange(); setOffer(e.target.checked); }} />
              Offer it at checkout and in customers&apos; accounts (unticked until they choose)
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="outline" size="sm" disabled={!initial.account || templates.isPending} onClick={() => templates.mutate()}>
              {templates.isPending ? "Loading…" : "Load approved templates"}
            </Button>
            {templates.error ? <span className="text-sm text-red-700">{errText(templates.error)}</span> : null}
            {templates.data ? <span className="text-sm text-muted-foreground">{templates.data.length} approved template{templates.data.length === 1 ? "" : "s"}.</span> : null}
          </div>
          <Table aria-label="WhatsApp events">
            <THead><tr><TH>Event</TH><TH>Template</TH><TH>Language</TH><TH>Values for {"{{1}}"}, {"{{2}}"}…</TH></tr></THead>
            <tbody>
              {initial.event_choices.map(({ code, label }) => {
                const e = events[code]!;
                const options = templates.data ?? [];
                return (
                  <tr key={code} className="align-top">
                    <TD>
                      <label className="flex items-center gap-2 font-medium">
                        <input type="checkbox" aria-label={`Send ${label}`} checked={e.enabled} onChange={(x) => set(code, { enabled: x.target.checked })} />
                        {label}
                      </label>
                      {problems[code] ? <span className="block text-xs text-red-700">{problems[code]}</span> : null}
                    </TD>
                    <TD>
                      {options.length ? (
                        <Select aria-label={`Template for ${label}`} value={options.some((t) => t.name === e.template && t.language === e.language) ? templateKey({ name: e.template, language: e.language }) : ""}
                          onChange={(x) => { const t = options.find((o) => templateKey(o) === x.target.value); if (t) set(code, applyTemplate(e, t)); }}>
                          <option value="">{e.template ? `${e.template} (not approved)` : "Choose…"}</option>
                          {options.map((t) => <option key={templateKey(t)} value={templateKey(t)}>{t.name} ({t.language})</option>)}
                        </Select>
                      ) : (
                        <Input aria-label={`Template for ${label}`} placeholder="template_name" value={e.template} onChange={(x) => set(code, { template: x.target.value })} />
                      )}
                      {options.find((t) => t.name === e.template && t.language === e.language)?.body ? (
                        <span className="mt-1 block text-xs text-muted-foreground">{options.find((t) => t.name === e.template && t.language === e.language)!.body}</span>
                      ) : null}
                    </TD>
                    <TD><Input aria-label={`Language for ${label}`} className="w-24" value={e.language} onChange={(x) => set(code, { language: x.target.value })} /></TD>
                    <TD>
                      <div className="grid gap-1">
                        {e.params.map((p, i) => (
                          <div key={i} className="flex items-center gap-1">
                            <span className="w-8 text-xs text-muted-foreground">{`{{${i + 1}}}`}</span>
                            <Select aria-label={`Value ${i + 1} for ${label}`} value={p} onChange={(x) => set(code, { params: e.params.map((q, j) => (j === i ? x.target.value : q)) })}>
                              <option value="">Choose…</option>
                              {initial.param_choices.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
                            </Select>
                            <Button type="button" size="sm" variant="ghost" aria-label={`Remove value ${i + 1} for ${label}`} onClick={() => set(code, { params: e.params.filter((_, j) => j !== i) })}>×</Button>
                          </div>
                        ))}
                        {e.params.length < 10 ? <Button type="button" size="sm" variant="ghost" className="justify-self-start" onClick={() => set(code, { params: [...e.params, ""] })}>Add value</Button> : null}
                        {e.params.length && !e.params.some((p) => !p) ? <span className="text-xs text-muted-foreground">{e.params.map((p) => labels[p] ?? p).join(" · ")}</span> : null}
                      </div>
                    </TD>
                  </tr>
                );
              })}
            </tbody>
          </Table>
          <div className="grid gap-1 rounded-md border border-border p-3 text-sm">
            <span className="font-medium">Webhook (delivery receipts and STOP replies)</span>
            <span className="text-xs text-muted-foreground">In your Meta app → WhatsApp → Configuration, set the callback URL and verify token, then subscribe to &ldquo;messages&rdquo;.</span>
            <span>Callback URL: <code>https://&lt;your store domain&gt;{initial.callback_url_path}</code></span>
            {initial.verify_token ? (
              <span className="flex flex-wrap items-center gap-2">
                Verify token: <code aria-label="WhatsApp verify token">{showToken ? initial.verify_token : "•".repeat(12)}</code>
                <Button type="button" size="sm" variant="ghost" onClick={() => setShowToken((s) => !s)}>{showToken ? "Hide" : "Show"}</Button>
              </span>
            ) : <span className="text-xs text-muted-foreground">Choose the account and save to see the verify token.</span>}
          </div>
          <div><Button type="submit" disabled={save.isPending || Object.keys(problems).length > 0}>Save WhatsApp settings</Button></div>
        </form>
        <WhatsAppMessages title="Recent messages" />
      </CardContent>
    </Card>
  );
}

/** The latest messages (for one order when given). */
export function WhatsAppMessages({ order, title }: { order?: string; title: string }) {
  const list = useQuery({
    queryKey: [...MESSAGES, order ?? "all"],
    queryFn: async ({ signal }) => (await adminApi.integrationsWhatsappMessagesList(order ? { order } : {}, { signal })).data,
  });
  const rows = (list.data ?? []).slice(0, order ? 50 : 20);
  if (!rows.length) return order ? null : <p className="mt-4 text-sm text-muted-foreground">No WhatsApp messages yet.</p>;
  return (
    <div className="mt-4 grid gap-2">
      <span className="text-sm font-medium">{title}</span>
      <Table aria-label={title}>
        <THead><tr><TH>When</TH>{order ? null : <TH>Order</TH>}<TH>Event</TH><TH>To</TH><TH>Status</TH></tr></THead>
        <tbody>
          {rows.map((m) => (
            <tr key={m.id}>
              <TD className="whitespace-nowrap text-xs">{formatDateTime(m.created_at)}</TD>
              {order ? null : <TD>{m.order_number}</TD>}
              <TD>{m.event_label}<span className="block text-xs text-muted-foreground">{m.template}</span></TD>
              <TD className="text-xs">+{m.phone}</TD>
              <TD><Badge tone={messageTone(m.status ?? "")}>{m.status_label}</Badge>{m.error ? <span className="block text-xs text-red-700">{m.error}</span> : null}</TD>
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

/** Order page: the WhatsApp messages sent about this order. */
export function OrderWhatsAppCard({ order }: { order: string }) {
  const list = useQuery({
    queryKey: [...MESSAGES, order],
    queryFn: async ({ signal }) => (await adminApi.integrationsWhatsappMessagesList({ order }, { signal })).data,
  });
  if (!list.data?.length) return null;
  return (
    <Card>
      <CardContent className="pt-4">
        <WhatsAppMessages order={order} title="WhatsApp messages" />
      </CardContent>
    </Card>
  );
}
