"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useDeferredValue, useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import { describeRule, newRule, type Rule, RULE_LABELS, type RuleKind, ruleErrors, splitPlaces } from "./audience-model";
import { MarketingNav } from "./marketing-screens";

const can = (perms: readonly string[], p: string) => perms.includes(p);
const SEGMENTS_KEY = ["/api/v1/admin/audience/segments"];

function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

export function AudienceScreen() {
  const { me } = useSession();
  const on = me.modules.includes("campaigns");
  return (
    <div className="grid gap-6">
      <MarketingNav />
      <PageHeader
        title="Audience"
        description="Who agreed to receive offers, by email and on WhatsApp, with the record of every choice. Segments pick customers by what they bought, spent and where they live."
      />
      {!on ? (
        <Alert>The marketing audience is off for this store. Turn on the Marketing audience module in Settings → Modules.</Alert>
      ) : (
        <>
          <Counts canExport={can(me.permissions, "campaigns.audience.export")} />
          <Segments canEdit={can(me.permissions, "campaigns.segment.edit")} />
          <History />
        </>
      )}
    </div>
  );
}

function Counts({ canExport }: { canExport: boolean }) {
  const q = useQuery({ queryKey: ["/api/v1/admin/audience"], queryFn: async ({ signal }) => (await adminApi.audienceCounts({ signal })).data });
  const d = q.data;
  if (!d) return null;
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Consent</CardTitle></CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-label="Consent counts">
          <div><dt className="text-muted-foreground">Email: yes</dt><dd className="text-xl font-semibold" data-testid="email-opted-in">{d.email.opted_in.toLocaleString("en-IN")}</dd></div>
          <div><dt className="text-muted-foreground">Email: no</dt><dd className="text-xl font-semibold" data-testid="email-opted-out">{d.email.opted_out.toLocaleString("en-IN")}</dd></div>
          <div><dt className="text-muted-foreground">WhatsApp: yes</dt><dd className="text-xl font-semibold">{d.whatsapp.opted_in.toLocaleString("en-IN")}</dd></div>
          <div><dt className="text-muted-foreground">WhatsApp: no</dt><dd className="text-xl font-semibold">{d.whatsapp.opted_out.toLocaleString("en-IN")}</dd></div>
        </dl>
        <p className="text-muted-foreground">
          {d.customers.toLocaleString("en-IN")} customer accounts. Only the latest choice for each address counts. Checkout asks with unticked boxes{d.whatsapp_offered ? "" : " (WhatsApp offers are asked for once WhatsApp is set up)"}.
        </p>
        {canExport ? (
          <div><a className="inline-flex h-9 items-center rounded-md border border-border px-3" href="/api/v1/admin/audience/export" download>Download email opt-ins (CSV)</a></div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function History() {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const found = useQuery({
    queryKey: ["/api/v1/admin/audience/consents", term],
    queryFn: async ({ signal }) => (await adminApi.audienceConsents({ q: term }, { signal })).data,
  });
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Consent history</CardTitle></CardHeader>
      <CardContent className="grid gap-3">
        <form role="search" className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setTerm(q.trim()); }}>
          <Input aria-label="Find an email or phone" placeholder="Email or phone" className="max-w-sm" value={q} onChange={(e) => setQ(e.target.value)} />
          <Button type="submit" variant="outline">Find</Button>
        </form>
        {found.data && !found.data.length ? <EmptyState>{term ? `Nothing recorded for “${term}”.` : "No choices recorded yet."}</EmptyState> : null}
        {found.data?.length ? (
          <Table aria-label="Consent history">
            <THead><tr><TH>When</TH><TH>Address</TH><TH>Choice</TH><TH>Where</TH></tr></THead>
            <tbody>
              {found.data.map((e) => (
                <tr key={e.id}>
                  <TD className="whitespace-nowrap text-xs">{formatDateTime(e.created_at)}</TD>
                  <TD className="text-sm">
                    {e.channel === "whatsapp" ? `+${e.address}` : e.address}
                    <span className="block text-xs text-muted-foreground">{e.channel_label}{e.customer_email && e.customer_email !== e.address ? ` · ${e.customer_email}` : ""}</span>
                  </TD>
                  <TD><Badge tone={e.granted ? "success" : "neutral"}>{e.granted ? "Yes" : "No"}</Badge></TD>
                  <TD className="text-xs">{e.source_label}{e.ip_address ? <span className="block text-muted-foreground">{e.ip_address}</span> : null}</TD>
                </tr>
              ))}
            </tbody>
          </Table>
        ) : null}
      </CardContent>
    </Card>
  );
}

function Segments({ canEdit }: { canEdit: boolean }) {
  const list = useQuery({ queryKey: SEGMENTS_KEY, queryFn: async ({ signal }) => (await adminApi.segmentsList({ signal })).data });
  const [editing, setEditing] = useState<adminApi.Segment | "new" | null>(null);
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Segments</CardTitle></CardHeader>
      <CardContent className="grid gap-3">
        {list.data?.length ? (
          <ul className="grid gap-1" aria-label="Segments">
            {list.data.map((s) => (
              <li key={s.id} className="flex items-center justify-between gap-3 border-t border-border pt-2 text-sm">
                <span><span className="font-medium">{s.name}</span><span className="block text-xs text-muted-foreground">{s.rules.length ? s.rules.map((r) => describeRule(r as Rule)).join(" · ") : "All customers"}</span></span>
                <Button size="sm" variant="outline" onClick={() => setEditing(s)}>{canEdit ? "Edit" : "View"}</Button>
              </li>
            ))}
          </ul>
        ) : list.data ? <p className="text-sm text-muted-foreground">No segments yet.</p> : null}
        {canEdit && editing === null ? <div><Button onClick={() => setEditing("new")}>New segment</Button></div> : null}
        {editing !== null ? (
          <SegmentEditor key={editing === "new" ? "new" : editing.id} segment={editing === "new" ? null : editing} canEdit={canEdit} onDone={() => setEditing(null)} />
        ) : null}
      </CardContent>
    </Card>
  );
}

function SegmentEditor({ segment, canEdit, onDone }: { segment: adminApi.Segment | null; canEdit: boolean; onDone: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(segment?.name ?? "");
  const [rules, setRules] = useState<Rule[]>((segment?.rules as Rule[] | undefined) ?? []);
  const [names, setNames] = useState<Record<string, string>>({});
  const deferred = useDeferredValue(rules);
  const preview = useQuery({
    queryKey: ["/api/v1/admin/audience/segments/preview", JSON.stringify(deferred)],
    queryFn: async ({ signal }) => (await adminApi.audienceSegmentsPreviewCreate({ rules: deferred as adminApi.SegmentRuleRequest[] }, { signal })).data,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const save = useMutation({
    mutationFn: async () => {
      const body = { name: name.trim(), rules: rules as adminApi.SegmentRuleRequest[] };
      return segment ? (await adminApi.audienceSegmentsPartialUpdate(segment.id, body)).data : (await adminApi.audienceSegmentsCreate(body)).data;
    },
    onSuccess: () => { void qc.invalidateQueries({ queryKey: SEGMENTS_KEY }); onDone(); },
  });
  const remove = useMutation({
    mutationFn: async () => adminApi.audienceSegmentsDestroy(segment!.id),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: SEGMENTS_KEY }); onDone(); },
  });
  const errs = fieldErrors(save.error);
  const previewErrs = fieldErrors(preview.error);
  const setRule = (i: number, r: Rule) => setRules(rules.map((x, j) => (j === i ? r : x)));
  return (
    <form aria-label="Segment" className="grid gap-4 rounded-md border p-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <FormField label="Name" name="name" maxLength={120} value={name} error={errs.name} disabled={!canEdit} onChange={(e) => setName(e.target.value)} />
      <div className="grid gap-3">
        <p className="text-sm font-medium">Customers who match every rule</p>
        {rules.length === 0 ? <p className="text-sm text-muted-foreground">No rules: all active customers.</p> : null}
        {rules.map((r, i) => (
          <RuleRow key={i} index={i} rule={r} disabled={!canEdit} names={names} onNames={(n) => setNames({ ...names, ...n })}
            errors={ruleErrors({ ...previewErrs, ...errs }, i)} onChange={(next) => setRule(i, next)} onRemove={() => setRules(rules.filter((_, j) => j !== i))} />
        ))}
        {canEdit && rules.length < 12 ? (
          <Field label="Add a rule" htmlFor="add-rule">
            <Select id="add-rule" className="w-72" value="" onChange={(e) => { if (e.target.value) setRules([...rules, newRule(e.target.value as RuleKind)]); }}>
              <option value="">Choose…</option>
              {(Object.keys(RULE_LABELS) as RuleKind[]).map((k) => <option key={k} value={k}>{RULE_LABELS[k]}</option>)}
            </Select>
          </Field>
        ) : null}
      </div>
      <div className="rounded-md bg-muted p-3 text-sm" aria-live="polite">
        {preview.data ? (
          <>
            <p data-testid="segment-count"><span className="font-semibold">{preview.data.count.toLocaleString("en-IN")}</span> customer{preview.data.count === 1 ? "" : "s"} match{preview.data.count === 1 ? "es" : ""} now{preview.isFetching ? " (updating…)" : ""}.</p>
            {preview.data.sample.length ? <p className="text-xs text-muted-foreground" data-testid="segment-sample">{preview.data.sample.map((m) => m.email).join(", ")}{preview.data.count > preview.data.sample.length ? ", …" : ""}</p> : null}
          </>
        ) : preview.error ? <p>Finish the rules to see how many customers match.</p> : <p>Counting…</p>}
      </div>
      {save.error && !Object.keys(errs).length ? <Alert variant="destructive">{(save.error as Error).message}</Alert> : null}
      <div className="flex flex-wrap gap-2">
        {canEdit ? <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save segment"}</Button> : null}
        <Button type="button" variant="outline" onClick={onDone}>{canEdit ? "Cancel" : "Close"}</Button>
        {canEdit && segment ? <Button type="button" variant="destructive" className="ml-auto" disabled={remove.isPending} onClick={() => { if (window.confirm(`Delete the segment “${segment.name}”?`)) remove.mutate(); }}>Delete</Button> : null}
      </div>
    </form>
  );
}

function RuleRow({ index, rule, disabled, names, onNames, errors, onChange, onRemove }: {
  index: number; rule: Rule; disabled: boolean; names: Record<string, string>;
  onNames: (n: Record<string, string>) => void; errors: string[]; onChange: (r: Rule) => void; onRemove: () => void;
}) {
  const id = `rule-${index}`;
  return (
    <fieldset className="grid gap-2 rounded-md border p-3" disabled={disabled} data-testid={id}>
      <legend className="px-1 text-sm font-medium">{RULE_LABELS[rule.rule]}</legend>
      <div className="flex flex-wrap items-end gap-2">
        {rule.rule === "orders_count" || rule.rule === "total_spent" ? (
          <>
            <Select aria-label="Compare" className="w-36" value={rule.op} onChange={(e) => onChange({ ...rule, op: e.target.value })}>
              <option value="gte">at least</option>
              <option value="lte">at most</option>
            </Select>
            <Input aria-label={rule.rule === "orders_count" ? "Orders" : "Amount (₹)"} inputMode="decimal" className="w-32" value={rule.value ?? ""} onChange={(e) => onChange({ ...rule, value: e.target.value })} />
          </>
        ) : null}
        {rule.rule === "last_order" ? (
          <Select aria-label="When" className="w-56" value={rule.op} onChange={(e) => onChange({ ...rule, op: e.target.value })}>
            <option value="within">in the last</option>
            <option value="not_within">not in the last</option>
          </Select>
        ) : null}
        {rule.rule === "last_order" || rule.rule === "signed_up" ? (
          <label className="flex items-center gap-2 text-sm">
            {rule.rule === "signed_up" ? "in the last" : null}
            <Input aria-label="Days" inputMode="numeric" className="w-24" value={String(rule.days ?? "")} onChange={(e) => onChange({ ...rule, days: Number(e.target.value) || 0 })} />
            days
          </label>
        ) : null}
        {rule.rule === "location" ? (
          <>
            <Select aria-label="Place" className="w-28" value={rule.field} onChange={(e) => onChange({ ...rule, field: e.target.value })}>
              <option value="city">City</option>
              <option value="state">State</option>
            </Select>
            <Input aria-label="Places (comma-separated)" placeholder="Pune, Mumbai" className="w-72" defaultValue={(rule.values ?? []).join(", ")} onChange={(e) => onChange({ ...rule, values: splitPlaces(e.target.value) })} />
          </>
        ) : null}
        {rule.rule === "points" ? (
          <Select aria-label="Points" className="w-48" value={rule.has ? "yes" : "no"} onChange={(e) => onChange({ ...rule, has: e.target.value === "yes" })}>
            <option value="yes">has points</option>
            <option value="no">has no points</option>
          </Select>
        ) : null}
        {rule.rule === "consent" ? (
          <Select aria-label="Channel" className="w-48" value={rule.channel} onChange={(e) => onChange({ ...rule, channel: e.target.value as "email" | "whatsapp" })}>
            <option value="email">by email</option>
            <option value="whatsapp">on WhatsApp</option>
          </Select>
        ) : null}
        {!disabled ? <Button type="button" size="sm" variant="ghost" className="ml-auto" onClick={onRemove}>Remove</Button> : null}
      </div>
      {rule.rule === "bought" ? <BoughtPicker rule={rule} names={names} onNames={onNames} onChange={onChange} /> : null}
      <p className="text-xs text-muted-foreground">{describeRule(rule, names)}</p>
      {errors.length ? <p className="text-xs text-destructive" role="alert">{errors.join(" ")}</p> : null}
    </fieldset>
  );
}

function BoughtPicker({ rule, names, onNames, onChange }: { rule: Rule; names: Record<string, string>; onNames: (n: Record<string, string>) => void; onChange: (r: Rule) => void }) {
  const cats = useQuery({ queryKey: ["/api/v1/admin/catalog/categories"], queryFn: async ({ signal }) => (await adminApi.catalogCategoriesList({ signal })).data });
  const [pq, setPq] = useState("");
  const found = useQuery({ queryKey: ["/api/v1/admin/catalog/products", { q: pq }], enabled: pq.length > 1, queryFn: async ({ signal }) => (await adminApi.catalogProductsList({ q: pq }, { signal })).data });
  const products = rule.product_ids ?? [];
  const categories = rule.category_ids ?? [];
  const catNames = Object.fromEntries((cats.data ?? []).map((c) => [c.id, c.name]));
  const label = (pid: string) => names[pid] ?? catNames[pid] ?? "A chosen item";
  return (
    <div className="grid gap-2">
      <div className="flex flex-wrap gap-2">
        <Select aria-label="Add a category" className="w-56" value="" onChange={(e) => {
          const v = e.target.value;
          if (v && !categories.includes(v)) { onNames({ [v]: catNames[v] ?? "" }); onChange({ ...rule, category_ids: [...categories, v] }); }
        }}>
          <option value="">Add a category…</option>
          {(cats.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
        <Input aria-label="Find a product" placeholder="Find a product" className="w-56" value={pq} onChange={(e) => setPq(e.target.value)} />
      </div>
      {pq.length > 1 && found.data?.results.length ? (
        <ul className="grid gap-1 text-sm" aria-label="Products found">
          {found.data.results.slice(0, 8).map((p) => (
            <li key={p.id}>
              <button type="button" className="rounded px-2 py-1 hover:bg-muted" onClick={() => {
                if (!products.includes(p.id)) { onNames({ [p.id]: p.name }); onChange({ ...rule, product_ids: [...products, p.id] }); }
                setPq("");
              }}>+ {p.name}</button>
            </li>
          ))}
        </ul>
      ) : null}
      {[...products, ...categories].length ? (
        <ul className="flex flex-wrap gap-1" aria-label="Chosen">
          {products.map((pid) => (
            <li key={pid}><Badge tone="info">{label(pid)} <button type="button" aria-label={`Remove ${label(pid)}`} onClick={() => onChange({ ...rule, product_ids: products.filter((x) => x !== pid) })}>×</button></Badge></li>
          ))}
          {categories.map((cid) => (
            <li key={cid}><Badge tone="neutral">{label(cid)} <button type="button" aria-label={`Remove ${label(cid)}`} onClick={() => onChange({ ...rule, category_ids: categories.filter((x) => x !== cid) })}>×</button></Badge></li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
