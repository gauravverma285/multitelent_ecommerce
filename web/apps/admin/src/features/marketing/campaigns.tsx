"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead, Textarea } from "@platform/ui";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useDeferredValue, useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { MediaLibrary } from "@/features/builder/media-picker";
import { formatDateTime } from "@/lib/format";

import {
  ACTION_LABELS, type Action, actionsFor, type Block, BLOCK_LABELS, blockErrors, type BlockType, cleanBlock,
  fillTemplate, localToIso, MAX_BLOCKS, MAX_PRODUCTS, moveBlock, newBlock, rate, resizeParams, sampleValue,
  type Status, statusTone, type WaParam,
} from "./campaigns-model";
import { MarketingNav } from "./marketing-screens";

const can = (perms: readonly string[], p: string) => perms.includes(p);
const LIST_KEY = ["/api/v1/admin/campaigns"];
const SETTINGS_KEY = ["/api/v1/admin/campaigns/settings"];
const detailKey = (id: string) => ["/api/v1/admin/campaigns", id];

function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

function Off() {
  return <Alert>Campaigns are off for this store. Turn on the Marketing audience module in Settings → Modules.</Alert>;
}

// --- list ---------------------------------------------------------------------------------------

export function CampaignsScreen() {
  const { me } = useSession();
  const on = me.modules.includes("campaigns");
  return (
    <div className="grid gap-6">
      <MarketingNav />
      <PageHeader
        title="Campaigns"
        description="Offers by email or WhatsApp, only to customers who agreed to receive them, sent at a steady hourly pace. Every email has an unsubscribe link; on WhatsApp a STOP reply turns offers off."
      />
      {!on ? <Off /> : (
        <>
          <Readiness canManage={can(me.permissions, "campaigns.settings.manage_settings")} />
          <CampaignList canEdit={can(me.permissions, "campaigns.campaign.edit")} />
        </>
      )}
    </div>
  );
}

function Readiness({ canManage }: { canManage: boolean }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: SETTINGS_KEY, queryFn: async ({ signal }) => (await adminApi.campaignSettings({ signal })).data });
  const [limit, setLimit] = useState<string | null>(null);
  const [waLimit, setWaLimit] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async () => (await adminApi.campaignSettingsUpdate({
      ...(limit !== null ? { hourly_limit: Number(limit) } : {}),
      ...(waLimit !== null ? { whatsapp_hourly_limit: Number(waLimit) } : {}),
    })).data,
    onSuccess: (d) => { qc.setQueryData(SETTINGS_KEY, d); setLimit(null); setWaLimit(null); },
  });
  const d = q.data;
  if (!d) return null;
  const errs = fieldErrors(save.error);
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Sending</CardTitle></CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {d.ready ? (
          <p data-testid="campaigns-ready"><Badge tone="success">Email ready</Badge> Email campaigns go out through your store&apos;s email server.</p>
        ) : (
          <Alert data-testid="campaigns-not-ready">
            <p className="font-medium">Before you can send a campaign:</p>
            <ul className="ml-5 list-disc">{d.problems.map((p) => <li key={p}>{p}</li>)}</ul>
            <p className="mt-1">Set these up in <Link className="underline" href="/settings/email">Settings → Email</Link> and <Link className="underline" href="/settings/tax">Settings → Tax</Link> (the postal address). You can still write campaigns and send yourself tests.</p>
          </Alert>
        )}
        {d.whatsapp_ready ? (
          <p data-testid="whatsapp-ready"><Badge tone="success">WhatsApp ready</Badge> WhatsApp campaigns use your WhatsApp Business account and its approved marketing templates.</p>
        ) : (
          <p data-testid="whatsapp-not-ready" className="text-muted-foreground"><Badge tone="neutral">WhatsApp</Badge> {d.whatsapp_problems.join(" ")}</p>
        )}
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          <FormField label="Emails per hour" name="hourly_limit" type="number" min={1} max={10000} className="w-40"
            value={limit ?? String(d.hourly_limit)} disabled={!canManage} error={errs.hourly_limit}
            hint="Most mail providers limit how many emails an account sends; stay under yours."
            onChange={(e) => setLimit(e.target.value)} />
          <FormField label="WhatsApp messages per hour" name="whatsapp_hourly_limit" type="number" min={1} max={10000} className="w-40"
            value={waLimit ?? String(d.whatsapp_hourly_limit)} disabled={!canManage} error={errs.whatsapp_hourly_limit}
            hint="Meta limits how many people your number reaches a day (250 at first)."
            onChange={(e) => setWaLimit(e.target.value)} />
          {canManage && (limit !== null || waLimit !== null) ? <Button type="submit" disabled={save.isPending}>Save</Button> : null}
        </form>
      </CardContent>
    </Card>
  );
}

function CampaignList({ canEdit }: { canEdit: boolean }) {
  const router = useRouter();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: LIST_KEY, queryFn: async ({ signal }) => (await adminApi.campaignsList({ signal })).data });
  const [name, setName] = useState("");
  const [channel, setChannel] = useState<"email" | "whatsapp">("email");
  const create = useMutation({
    mutationFn: async () => (await adminApi.campaignsCreate({ name: name.trim(), channel })).data,
    onSuccess: (c) => { void qc.invalidateQueries({ queryKey: LIST_KEY }); router.push(`/marketing/campaigns/${c.id}`); },
  });
  const errs = fieldErrors(create.error);
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Campaigns</CardTitle></CardHeader>
      <CardContent className="grid gap-3">
        {canEdit ? (
          <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate(); }}>
            <FormField label="New campaign" name="campaign_name" placeholder="Name (only you see it)" className="w-72" maxLength={120}
              value={name} error={errs.name} onChange={(e) => setName(e.target.value)} />
            <Field label="Channel" htmlFor="campaign-channel">
              <Select id="campaign-channel" className="w-36" value={channel} onChange={(e) => setChannel(e.target.value as "email" | "whatsapp")}>
                <option value="email">Email</option>
                <option value="whatsapp">WhatsApp</option>
              </Select>
            </Field>
            <Button type="submit" disabled={!name.trim() || create.isPending}>Create</Button>
          </form>
        ) : null}
        {list.data && !list.data.length ? <EmptyState>No campaigns yet.</EmptyState> : null}
        {list.data?.length ? (
          <Table aria-label="Campaigns">
            <THead><tr><TH>Name</TH><TH>Channel</TH><TH>Status</TH><TH>Audience</TH><TH>Sent</TH><TH>When</TH></tr></THead>
            <tbody>
              {list.data.map((c) => (
                <tr key={c.id}>
                  <TD><Link className="font-medium underline-offset-2 hover:underline" href={`/marketing/campaigns/${c.id}`}>{c.name}</Link>{c.channel === "email" ? <span className="block text-xs text-muted-foreground">{c.subject || "No subject yet"}</span> : null}</TD>
                  <TD className="text-sm">{c.channel === "whatsapp" ? "WhatsApp" : "Email"}</TD>
                  <TD><Badge tone={statusTone(c.status as Status)}>{c.status_label}</Badge></TD>
                  <TD className="text-sm">{c.segment_name || "Everyone who agreed"}</TD>
                  <TD className="text-sm">{c.sent.toLocaleString("en-IN")}</TD>
                  <TD className="whitespace-nowrap text-xs">{c.finished_at ? `Finished ${formatDateTime(c.finished_at)}` : c.started_at ? `Started ${formatDateTime(c.started_at)}` : c.send_at ? `Scheduled ${formatDateTime(c.send_at)}` : `Created ${formatDateTime(c.created_at)}`}</TD>
                </tr>
              ))}
            </tbody>
          </Table>
        ) : null}
      </CardContent>
    </Card>
  );
}

// --- one campaign -------------------------------------------------------------------------------

export function CampaignScreen({ id }: { id: string }) {
  const { me } = useSession();
  const on = me.modules.includes("campaigns");
  const q = useQuery({ queryKey: detailKey(id), enabled: on, queryFn: async ({ signal }) => (await adminApi.campaignsRetrieve(id, { signal })).data });
  const c = q.data;
  return (
    <div className="grid gap-6">
      <MarketingNav />
      <PageHeader
        title={c?.name ?? "Campaign"}
        description={c ? `${c.status_label}${c.segment_name ? ` · ${c.segment_name}` : " · Everyone who agreed"}` : undefined}
        actions={<Link href="/marketing/campaigns" className="inline-flex h-9 items-center rounded-md border border-border px-3 text-sm">All campaigns</Link>}
      />
      {!on ? <Off /> : q.error ? <Alert variant="destructive">{q.error.message}</Alert> : c ? (
        <>
          {c.last_error ? <Alert variant="destructive" data-testid="campaign-error">{c.last_error}</Alert> : null}
          <Controls c={c} canPublish={can(me.permissions, "campaigns.campaign.publish")} canEdit={can(me.permissions, "campaigns.campaign.edit")} />
          {c.channel === "whatsapp" ? (
            c.status === "draft" && can(me.permissions, "campaigns.campaign.edit")
              ? <WhatsAppEditor key={c.id} c={c} />
              : <><WhatsAppReport c={c} /><WhatsAppSummary c={c} /></>
          ) : c.status === "draft" && can(me.permissions, "campaigns.campaign.edit")
            ? <Editor key={c.id} c={c} />
            : <><Report c={c} /><ReadOnlyPreview c={c} /></>}
        </>
      ) : null}
    </div>
  );
}

function Controls({ c, canPublish, canEdit }: { c: adminApi.CampaignDetail; canPublish: boolean; canEdit: boolean }) {
  const qc = useQueryClient();
  const router = useRouter();
  const status = c.status as Status;
  const [when, setWhen] = useState("");
  const [confirming, setConfirming] = useState(false);
  const done = (d: adminApi.CampaignDetail) => { qc.setQueryData(detailKey(c.id), d); void qc.invalidateQueries({ queryKey: LIST_KEY }); setConfirming(false); };
  const test = useMutation({ mutationFn: async () => (await adminApi.campaignsTestCreate(c.id)).data });
  const schedule = useMutation({
    mutationFn: async () => (await adminApi.campaignsScheduleCreate(c.id, { send_at: localToIso(when) })).data,
    onSuccess: done,
  });
  const act = useMutation({
    mutationFn: async (a: Action) => {
      const fn = { unschedule: adminApi.campaignsUnschedule, pause: adminApi.campaignsPause, resume: adminApi.campaignsResume, cancel: adminApi.campaignsCancel }[a];
      return (await fn(c.id)).data;
    },
    onSuccess: done,
  });
  const remove = useMutation({
    mutationFn: async () => adminApi.campaignsDestroy(c.id),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: LIST_KEY }); router.push("/marketing/campaigns"); },
  });
  const error = test.error ?? schedule.error ?? act.error ?? remove.error;
  return (
    <Card>
      <CardContent className="grid gap-3 pt-6 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={statusTone(status)} data-testid="campaign-status">{c.status_label}</Badge>
          {c.send_at && status === "scheduled" ? <span>Sends {formatDateTime(c.send_at)}</span> : null}
          <span className="text-muted-foreground">{status === "draft" ? `${c.reachable.toLocaleString("en-IN")} customers would get it now.` : null}</span>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          {canEdit && c.channel === "email" ? <Button variant="outline" onClick={() => test.mutate()} disabled={test.isPending}>{test.isPending ? "Sending…" : "Send me a test"}</Button> : null}
          {status === "draft" && canPublish ? (
            confirming ? (
              <>
                <span role="status">Send to {c.reachable.toLocaleString("en-IN")} customers {when ? `on ${formatDateTime(localToIso(when) ?? "")}` : "now"}?</span>
                <Button onClick={() => schedule.mutate()} disabled={schedule.isPending}>Yes, {when ? "schedule" : "send"}</Button>
                <Button variant="ghost" onClick={() => setConfirming(false)}>No</Button>
              </>
            ) : (
              <>
                <Field label="Send at (empty = now)" htmlFor="send-at">
                  <Input id="send-at" type="datetime-local" className="w-56" value={when} onChange={(e) => setWhen(e.target.value)} />
                </Field>
                <Button onClick={() => setConfirming(true)}>{when ? "Schedule" : "Send now"}</Button>
              </>
            )
          ) : null}
          {canPublish ? actionsFor(status).map((a) => (
            <Button key={a} variant={a === "cancel" ? "destructive" : "outline"} disabled={act.isPending}
              onClick={() => { if (a !== "cancel" || window.confirm("Cancel this campaign? Emails not yet sent will not be sent.")) act.mutate(a); }}>
              {ACTION_LABELS[a]}
            </Button>
          )) : null}
          {status === "draft" && canEdit ? (
            <Button variant="ghost" onClick={() => { if (window.confirm("Delete this draft?")) remove.mutate(); }}>Delete draft</Button>
          ) : null}
        </div>
        {test.data ? <p role="status" data-testid="test-sent">Test sent to {test.data.sent_to}{test.data.via === "platform" ? " (through the platform, because your store has no email server yet; real campaigns need your own)" : ""}.</p> : null}
        {error ? <Alert variant="destructive">{error.message}</Alert> : null}
      </CardContent>
    </Card>
  );
}

function Report({ c }: { c: adminApi.CampaignDetail }) {
  const r = c.report;
  const rows: [string, string, string?][] = [
    ["Recipients", r.total.toLocaleString("en-IN")],
    ["Sent", r.sent.toLocaleString("en-IN"), r.queued ? `${r.queued.toLocaleString("en-IN")} waiting` : undefined],
    ["Opened", r.opened.toLocaleString("en-IN"), `${rate(r.opened, r.sent)} · approximate`],
    ["Clicked", r.clicked.toLocaleString("en-IN"), rate(r.clicked, r.sent)],
    ["Unsubscribed", r.unsubscribed.toLocaleString("en-IN"), rate(r.unsubscribed, r.sent)],
    ["Orders", r.orders.toLocaleString("en-IN"), "within 7 days of a click"],
    ["Revenue", `₹${Number(r.revenue).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`],
  ];
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Report</CardTitle></CardHeader>
      <CardContent className="grid gap-2 text-sm">
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-label="Campaign report">
          {rows.map(([k, v, note]) => (
            <div key={k}><dt className="text-muted-foreground">{k}</dt><dd className="text-xl font-semibold" data-testid={`report-${k.toLowerCase()}`}>{v}</dd>{note ? <dd className="text-xs text-muted-foreground">{note}</dd> : null}</div>
          ))}
        </dl>
        {r.failed || r.skipped ? <p className="text-muted-foreground">{r.failed} failed, {r.skipped} skipped (they unsubscribed before their turn, or the campaign was cancelled).</p> : null}
      </CardContent>
    </Card>
  );
}

function PreviewFrame({ html, title }: { html: string | undefined; title: string }) {
  // sandbox="" : no scripts, no forms, no navigation of this page.
  return html ? <iframe title={title} sandbox="" srcDoc={html} className="h-[640px] w-full rounded-md border border-border bg-white" /> : <div className="h-40 rounded-md border border-dashed border-border" />;
}

function ReadOnlyPreview({ c }: { c: adminApi.CampaignDetail }) {
  const p = useQuery({
    queryKey: ["/api/v1/admin/campaigns/preview", c.id],
    queryFn: async ({ signal }) => (await adminApi.campaignsPreviewCreate({ subject: c.subject ?? "", preheader: c.preheader ?? "", blocks: c.blocks as adminApi.CampaignBlockRequest[] }, { signal })).data,
    retry: false,
  });
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">{c.subject}</CardTitle></CardHeader>
      <CardContent>{p.error ? <Alert variant="destructive">{p.error.message}</Alert> : <PreviewFrame html={p.data?.html} title="Email preview" />}</CardContent>
    </Card>
  );
}

// --- the editor ---------------------------------------------------------------------------------

function Editor({ c }: { c: adminApi.CampaignDetail }) {
  const qc = useQueryClient();
  const [name, setName] = useState(c.name);
  const [subject, setSubject] = useState(c.subject ?? "");
  const [preheader, setPreheader] = useState(c.preheader ?? "");
  const [segment, setSegment] = useState(c.segment ?? "");
  const [blocks, setBlocks] = useState<Block[]>(c.blocks as Block[]);
  const [dirty, setDirty] = useState(false);
  const segments = useQuery({ queryKey: ["/api/v1/admin/audience/segments"], queryFn: async ({ signal }) => (await adminApi.segmentsList({ signal })).data });
  const body = { subject, preheader, blocks: blocks.map(cleanBlock) as adminApi.CampaignBlockRequest[] };
  const deferred = useDeferredValue(JSON.stringify(body));
  const preview = useQuery({
    queryKey: ["/api/v1/admin/campaigns/preview", deferred],
    queryFn: async ({ signal }) => (await adminApi.campaignsPreviewCreate(JSON.parse(deferred) as adminApi.CampaignPreviewRequestRequest, { signal })).data,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const save = useMutation({
    mutationFn: async () => (await adminApi.campaignsPartialUpdate(c.id, { ...body, name: name.trim(), segment: segment || null })).data,
    onSuccess: (d) => { qc.setQueryData(detailKey(c.id), d); void qc.invalidateQueries({ queryKey: LIST_KEY }); setDirty(false); },
  });
  const errs = { ...fieldErrors(preview.error), ...fieldErrors(save.error) };
  const edit = <T,>(set: (v: T) => void) => (v: T) => { set(v); setDirty(true); };
  const setBlock = (i: number, b: Block) => edit(setBlocks)(blocks.map((x, j) => (j === i ? b : x)));
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader><CardTitle className="text-base">Content</CardTitle></CardHeader>
        <CardContent>
          <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
            <FormField label="Name (only you see it)" name="name" maxLength={120} value={name} error={errs.name} onChange={(e) => edit(setName)(e.target.value)} />
            <FormField label="Subject" name="subject" maxLength={150} value={subject} error={errs.subject} onChange={(e) => edit(setSubject)(e.target.value)} />
            <FormField label="Preview text" name="preheader" maxLength={150} value={preheader} error={errs.preheader} hint="Shown after the subject in most inboxes." onChange={(e) => edit(setPreheader)(e.target.value)} />
            <Field label="Who gets it" htmlFor="campaign-segment" error={errs.segment} hint="Only customers who agreed to receive offers by email, and have not unsubscribed, ever get a campaign.">
              <Select id="campaign-segment" value={segment} onChange={(e) => edit(setSegment)(e.target.value)}>
                <option value="">Everyone who agreed</option>
                {(segments.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </Select>
            </Field>
            <fieldset className="grid gap-3">
              <legend className="mb-1 text-sm font-medium">Blocks</legend>
              {errs.blocks ? <p role="alert" className="text-xs text-destructive">{errs.blocks}</p> : null}
              {blocks.map((b, i) => (
                <BlockEditor key={i} i={i} b={b} count={blocks.length} errors={blockErrors(errs, i)}
                  onChange={(nb) => setBlock(i, nb)}
                  onMove={(dir) => edit(setBlocks)(moveBlock(blocks, i, dir))}
                  onRemove={() => edit(setBlocks)(blocks.filter((_, j) => j !== i))} />
              ))}
              {blocks.length < MAX_BLOCKS ? (
                <Select aria-label="Add a block" className="w-56" value="" onChange={(e) => { if (e.target.value) edit(setBlocks)([...blocks, newBlock(e.target.value as BlockType)]); }}>
                  <option value="">Add a block…</option>
                  {(Object.keys(BLOCK_LABELS) as BlockType[]).map((t) => <option key={t} value={t}>{BLOCK_LABELS[t]}</option>)}
                </Select>
              ) : null}
            </fieldset>
            <p className="text-xs text-muted-foreground">Every email ends with your store name, postal address and an unsubscribe link; these are added for you.</p>
            <div className="flex items-center gap-3">
              <Button type="submit" disabled={save.isPending || !dirty}>{save.isPending ? "Saving…" : "Save draft"}</Button>
              {save.isSuccess && !dirty ? <span role="status" className="text-sm text-muted-foreground">Saved.</span> : null}
              {dirty ? <span className="text-sm text-muted-foreground">Unsaved changes. Tests and sending use the saved draft.</span> : null}
            </div>
            {save.error && !Object.keys(fieldErrors(save.error)).length ? <Alert variant="destructive">{save.error.message}</Alert> : null}
          </form>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle className="text-base">Preview</CardTitle></CardHeader>
        <CardContent className="grid gap-2">
          {preview.error ? <p className="text-sm text-destructive" role="alert">Fix the marked fields to see the preview.</p> : null}
          <PreviewFrame html={preview.data?.html} title="Email preview" />
          <p className="text-xs text-muted-foreground">Links in the preview are the real ones; in sent emails they also count clicks.</p>
        </CardContent>
      </Card>
    </div>
  );
}

function BlockEditor({ i, b, count, errors, onChange, onMove, onRemove }: {
  i: number; b: Block; count: number; errors: Record<string, string>;
  onChange: (b: Block) => void; onMove: (dir: -1 | 1) => void; onRemove: () => void;
}) {
  const id = (f: string) => `block-${i}-${f}`;
  const label = `${BLOCK_LABELS[b.type]} (block ${i + 1})`;
  return (
    <div className="grid gap-2 rounded-md border border-border p-3" role="group" aria-label={label}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium">{label}</span>
        <span className="flex gap-1">
          <Button type="button" size="sm" variant="ghost" aria-label={`Move ${label} up`} disabled={i === 0} onClick={() => onMove(-1)}>↑</Button>
          <Button type="button" size="sm" variant="ghost" aria-label={`Move ${label} down`} disabled={i === count - 1} onClick={() => onMove(1)}>↓</Button>
          <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${label}`} onClick={onRemove}>×</Button>
        </span>
      </div>
      {errors[""] ? <p role="alert" className="text-xs text-destructive">{errors[""]}</p> : null}
      {b.type === "heading" ? (
        <FormField label="Heading" name={id("text")} id={id("text")} maxLength={200} value={b.text ?? ""} error={errors.text} onChange={(e) => onChange({ ...b, text: e.target.value })} />
      ) : null}
      {b.type === "text" ? (
        <Field label="Text" htmlFor={id("text")} error={errors.text} hint="**bold**, *italic*, [link text](https://…). A blank line starts a new paragraph.">
          <Textarea id={id("text")} rows={4} maxLength={5000} value={b.text ?? ""} onChange={(e) => onChange({ ...b, text: e.target.value })} />
        </Field>
      ) : null}
      {b.type === "image" ? <ImageBlock b={b} id={id} errors={errors} onChange={onChange} /> : null}
      {b.type === "button" ? (
        <div className="grid gap-2 sm:grid-cols-2">
          <FormField label="Button text" name={id("label")} id={id("label")} maxLength={60} value={b.label ?? ""} error={errors.label} onChange={(e) => onChange({ ...b, label: e.target.value })} />
          <FormField label="Link" name={id("url")} id={id("url")} placeholder="/c/new or https://…" value={b.url ?? ""} error={errors.url} onChange={(e) => onChange({ ...b, url: e.target.value })} />
        </div>
      ) : null}
      {b.type === "products" ? <ProductsBlock b={b} error={errors.product_ids} onChange={onChange} /> : null}
      {b.type === "coupon" ? (
        <div className="grid gap-2 sm:grid-cols-2">
          <FormField label="Coupon code" name={id("code")} id={id("code")} value={b.code ?? ""} error={errors.code} hint="An active coupon from Coupons & promotions." onChange={(e) => onChange({ ...b, code: e.target.value.toUpperCase() })} />
          <FormField label="Line above the code" name={id("ctext")} id={id("ctext")} maxLength={200} value={b.text ?? ""} error={errors.text} onChange={(e) => onChange({ ...b, text: e.target.value })} />
        </div>
      ) : null}
    </div>
  );
}

function ImageBlock({ b, id, errors, onChange }: { b: Block; id: (f: string) => string; errors: Record<string, string>; onChange: (b: Block) => void }) {
  const [open, setOpen] = useState(false);
  const [url, setUrl] = useState("");
  return (
    <div className="grid gap-2">
      <div className="flex items-center gap-3">
        {/* eslint-disable-next-line @next/next/no-img-element -- tenant media */}
        {url ? <img src={url} alt="" className="h-16 w-16 rounded border border-border object-cover" /> : null}
        <Button type="button" size="sm" variant="outline" onClick={() => setOpen(true)}>{b.media_id ? "Change image" : "Choose image"}</Button>
        {b.media_id && !url ? <span className="text-xs text-muted-foreground">Image chosen</span> : null}
      </div>
      {errors.media_id ? <p role="alert" className="text-xs text-destructive">{errors.media_id}</p> : null}
      <div className="grid gap-2 sm:grid-cols-2">
        <FormField label="Description (for people who can't see images)" name={id("alt")} id={id("alt")} maxLength={200} value={b.alt ?? ""} error={errors.alt} onChange={(e) => onChange({ ...b, alt: e.target.value })} />
        <FormField label="Link (optional)" name={id("link")} id={id("link")} placeholder="/p/mug or https://…" value={b.link ?? ""} error={errors.link} onChange={(e) => onChange({ ...b, link: e.target.value })} />
      </div>
      {open ? <MediaLibrary onClose={() => setOpen(false)} onPick={(m) => { setUrl(m.url); onChange({ ...b, media_id: m.id }); setOpen(false); }} /> : null}
    </div>
  );
}

function ProductsBlock({ b, error, onChange }: { b: Block; error: string | undefined; onChange: (b: Block) => void }) {
  const [pq, setPq] = useState("");
  const [names, setNames] = useState<Record<string, string>>({});
  const found = useQuery({ queryKey: ["/api/v1/admin/catalog/products", { q: pq }], enabled: pq.length > 1, queryFn: async ({ signal }) => (await adminApi.catalogProductsList({ q: pq }, { signal })).data });
  const ids = b.product_ids ?? [];
  return (
    <div className="grid gap-2">
      {ids.length < MAX_PRODUCTS ? <Input aria-label="Find a product" placeholder="Find a product" className="w-64" value={pq} onChange={(e) => setPq(e.target.value)} /> : null}
      {pq.length > 1 && found.data?.results.length ? (
        <ul className="grid gap-1 text-sm" aria-label="Products found">
          {found.data.results.slice(0, 8).map((p) => (
            <li key={p.id}>
              <button type="button" className="rounded px-2 py-1 hover:bg-muted" onClick={() => {
                if (!ids.includes(p.id)) { setNames((n) => ({ ...n, [p.id]: p.name })); onChange({ ...b, product_ids: [...ids, p.id] }); }
                setPq("");
              }}>+ {p.name}</button>
            </li>
          ))}
        </ul>
      ) : null}
      {ids.length ? (
        <ul className="flex flex-wrap gap-1" aria-label="Chosen products">
          {ids.map((pid) => {
            const n = names[pid] ?? "A chosen product";
            return <li key={pid}><Badge tone="info">{n} <button type="button" aria-label={`Remove ${n}`} onClick={() => onChange({ ...b, product_ids: ids.filter((x) => x !== pid) })}>×</button></Badge></li>;
          })}
        </ul>
      ) : <p className="text-xs text-muted-foreground">Up to {MAX_PRODUCTS} products, shown with their picture and price.</p>}
      {error ? <p role="alert" className="text-xs text-destructive">{error}</p> : null}
    </div>
  );
}

// --- WhatsApp -----------------------------------------------------------------------------------

const TEMPLATES_KEY = ["/api/v1/admin/campaigns/whatsapp-templates"];

function WhatsAppEditor({ c }: { c: adminApi.CampaignDetail }) {
  const qc = useQueryClient();
  const { me } = useSession();
  const [name, setName] = useState(c.name);
  const [segment, setSegment] = useState(c.segment ?? "");
  const [template, setTemplate] = useState(c.template ? `${c.template}|${c.language ?? ""}` : "");
  const [params, setParams] = useState<WaParam[]>((c.params as WaParam[] | undefined) ?? []);
  const [coupon, setCoupon] = useState(c.coupon_code ?? "");
  const [dirty, setDirty] = useState(false);
  const segments = useQuery({ queryKey: ["/api/v1/admin/audience/segments"], queryFn: async ({ signal }) => (await adminApi.segmentsList({ signal })).data });
  const templates = useQuery({ queryKey: TEMPLATES_KEY, enabled: false, retry: false, queryFn: async ({ signal }) => (await adminApi.campaignWhatsappTemplates({ signal })).data });
  const [tName, tLang] = template.split("|");
  const chosen = templates.data?.templates.find((x) => x.name === tName && x.language === tLang);
  const save = useMutation({
    mutationFn: async () => (await adminApi.campaignsPartialUpdate(c.id, {
      name: name.trim(), segment: segment || null, template: tName ?? "", language: tLang ?? "",
      params, coupon_code: params.includes("coupon_code") ? coupon : "",
    })).data,
    onSuccess: (d) => { qc.setQueryData(detailKey(c.id), d); void qc.invalidateQueries({ queryKey: LIST_KEY }); setDirty(false); },
  });
  const errs = fieldErrors(save.error);
  const touch = () => setDirty(true);
  const labels = Object.fromEntries((templates.data?.param_choices ?? []).map((p) => [p.code, p.label]));
  const store = me.tenant?.name ?? "";
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader><CardTitle className="text-base">Message</CardTitle></CardHeader>
        <CardContent>
          <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
            <FormField label="Name (only you see it)" name="name" maxLength={120} value={name} error={errs.name} onChange={(e) => { setName(e.target.value); touch(); }} />
            <Field label="Who gets it" htmlFor="campaign-segment" error={errs.segment} hint="Only customers who agreed to WhatsApp offers. Agreeing to order updates on WhatsApp does not count.">
              <Select id="campaign-segment" value={segment} onChange={(e) => { setSegment(e.target.value); touch(); }}>
                <option value="">Everyone who agreed</option>
                {(segments.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </Select>
            </Field>
            <div className="grid gap-2">
              <div className="flex flex-wrap items-end gap-2">
                <Field label="Template" htmlFor="campaign-template" error={errs.template} hint="Templates Meta approved in the Marketing category. Create them in WhatsApp Manager.">
                  <Select id="campaign-template" className="w-72" value={template} onChange={(e) => {
                    setTemplate(e.target.value); touch();
                    const [n, l] = e.target.value.split("|");
                    const t = templates.data?.templates.find((x) => x.name === n && x.language === l);
                    if (t) setParams((p) => resizeParams(p, t.params));
                  }}>
                    <option value="">{templates.data ? "Choose a template…" : c.template ? `${c.template} (${c.language})` : "Load the templates first"}</option>
                    {c.template && !chosen ? <option value={`${c.template}|${c.language ?? ""}`} hidden>{c.template} ({c.language})</option> : null}
                    {(templates.data?.templates ?? []).map((x) => <option key={`${x.name}|${x.language}`} value={`${x.name}|${x.language}`}>{x.name} ({x.language})</option>)}
                  </Select>
                </Field>
                <Button type="button" variant="outline" onClick={() => void templates.refetch()} disabled={templates.isFetching}>
                  {templates.isFetching ? "Loading…" : "Load approved templates"}
                </Button>
              </div>
              {templates.error ? <Alert variant="destructive">{templates.error.message}</Alert> : null}
              {templates.data && !templates.data.templates.length ? <p className="text-sm text-muted-foreground">No approved marketing templates yet. Create one in WhatsApp Manager and wait for Meta to approve it.</p> : null}
            </div>
            {params.length ? (
              <fieldset className="grid gap-2">
                <legend className="mb-1 text-sm font-medium">Values</legend>
                {errs.params ? <p role="alert" className="text-xs text-destructive">{errs.params}</p> : null}
                {params.map((p, i) => (
                  <Field key={i} label={`{{${i + 1}}}`} htmlFor={`param-${i}`}>
                    <Select id={`param-${i}`} className="w-64" value={p} onChange={(e) => { setParams(params.map((x, j) => (j === i ? (e.target.value as WaParam) : x))); touch(); }}>
                      {(["customer_name", "store_name", "coupon_code", "store_link"] as WaParam[]).map((k) => <option key={k} value={k}>{labels[k] ?? k}</option>)}
                    </Select>
                  </Field>
                ))}
              </fieldset>
            ) : null}
            {params.includes("coupon_code") ? (
              <FormField label="Coupon code" name="coupon_code" value={coupon} error={errs.coupon_code} hint="An active coupon from Coupons & promotions." onChange={(e) => { setCoupon(e.target.value.toUpperCase()); touch(); }} />
            ) : null}
            <Alert data-testid="whatsapp-cost">Meta bills your WhatsApp Business account for each marketing message delivered. Meta also limits how many marketing messages one person receives; those not delivered for that reason are shown in the report.</Alert>
            <div className="flex items-center gap-3">
              <Button type="submit" disabled={save.isPending || !dirty}>{save.isPending ? "Saving…" : "Save draft"}</Button>
              {save.isSuccess && !dirty ? <span role="status" className="text-sm text-muted-foreground">Saved.</span> : null}
              {dirty ? <span className="text-sm text-muted-foreground">Unsaved changes. Sending uses the saved draft.</span> : null}
            </div>
            {save.error && !Object.keys(errs).length ? <Alert variant="destructive">{save.error.message}</Alert> : null}
          </form>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle className="text-base">Preview</CardTitle></CardHeader>
        <CardContent className="grid gap-2">
          {chosen ? (
            <div className="max-w-sm whitespace-pre-wrap rounded-lg bg-green-50 p-3 text-sm shadow-sm" data-testid="whatsapp-preview">
              {fillTemplate(chosen.body, params.map((p) => sampleValue(p, store, coupon)))}
            </div>
          ) : <p className="text-sm text-muted-foreground">Load the approved templates and choose one to see the message.</p>}
          <p className="text-xs text-muted-foreground">With sample values. Each customer gets their own first name; the header, footer and buttons are the ones approved in the template.</p>
        </CardContent>
      </Card>
    </div>
  );
}

function WhatsAppSummary({ c }: { c: adminApi.CampaignDetail }) {
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Message</CardTitle></CardHeader>
      <CardContent className="text-sm">
        <p>Template <span className="font-medium">{c.template || "none"}</span>{c.language ? ` (${c.language})` : ""}{c.coupon_code ? ` · coupon ${c.coupon_code}` : ""}</p>
      </CardContent>
    </Card>
  );
}

function WhatsAppReport({ c }: { c: adminApi.CampaignDetail }) {
  const r = c.report;
  const n = (x: number) => x.toLocaleString("en-IN");
  const rows: [string, string, string?][] = [
    ["Recipients", n(r.total)],
    ["Sent", n(r.sent), r.queued ? `${n(r.queued)} waiting` : "accepted by WhatsApp"],
    ["Delivered", n(r.delivered), rate(r.delivered, r.sent)],
    ["Read", n(r.read), `${rate(r.read, r.sent)} · when read receipts are on`],
    ["Failed", n(r.failed), r.meta_limited ? `${n(r.meta_limited)} not delivered (Meta limit)` : undefined],
    ["Skipped", n(r.skipped), "turned offers off, or cancelled"],
  ];
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Report</CardTitle></CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3" aria-label="Campaign report">
          {rows.map(([k, v, note]) => (
            <div key={k}><dt className="text-muted-foreground">{k}</dt><dd className="text-xl font-semibold" data-testid={`report-${k.toLowerCase()}`}>{v}</dd>{note ? <dd className="text-xs text-muted-foreground">{note}</dd> : null}</div>
          ))}
        </dl>
        {r.failure_reasons.length ? (
          <div>
            <p className="font-medium">Why messages failed</p>
            <ul className="ml-5 list-disc" aria-label="Failure reasons">
              {r.failure_reasons.map((f) => <li key={f.reason}>{f.reason}: {n(f.count)}</li>)}
            </ul>
          </div>
        ) : null}
        <p className="text-xs text-muted-foreground">Links in approved templates are fixed by Meta, so clicks are not counted.</p>
      </CardContent>
    </Card>
  );
}
