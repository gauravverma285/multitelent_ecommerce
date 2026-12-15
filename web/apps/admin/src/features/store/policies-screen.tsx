"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { PolicyText } from "@platform/sections";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader, TD, TH, THead, Table, Textarea } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";

const LIST = ["/api/v1/admin/policies"];
const detailKey = (kind: string) => ["/api/v1/admin/policies", kind];
export const POLICY_KINDS = ["terms", "privacy", "refund", "shipping"] as const;

function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return Object.keys(err.fields).length ? "Please fix the highlighted fields." : err.message;
  return err instanceof Error ? err.message : "Something went wrong.";
}

function when(iso: string | null | undefined): string {
  return iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—";
}

export function PoliciesScreen() {
  const q = useQuery({ queryKey: LIST, queryFn: async ({ signal }) => (await adminApi.policiesList({ signal })).data });
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Policies"
        description="Terms, privacy, refund and shipping pages for your store. Published policies are linked from the store footer and checkout, and the privacy policy is needed for app store listings."
      />
      <Alert>
        The starting templates are drafts to adapt to how your business works. They are not legal advice: have them reviewed before you publish.
      </Alert>
      {q.error ? <Alert variant="destructive">{errText(q.error)}</Alert> : null}
      {q.data ? (
        <Table aria-label="Store policies">
          <THead>
            <tr>
              <TH>Policy</TH>
              <TH>Status</TH>
              <TH>Last saved</TH>
              <TH>
                <span className="sr-only">Actions</span>
              </TH>
            </tr>
          </THead>
          <tbody>
            {q.data.map((p) => (
              <tr key={p.kind}>
                <TD>{p.exists ? p.title : p.label}</TD>
                <TD>
                  {p.published ? (
                    <Badge tone="success">Published</Badge>
                  ) : p.exists ? (
                    <Badge tone="neutral">Draft</Badge>
                  ) : (
                    <Badge tone="neutral">Not written</Badge>
                  )}
                  {p.placeholders.length ? <span className="ml-2 text-xs text-muted-foreground">{p.placeholders.length} detail(s) to fill in</span> : null}
                </TD>
                <TD>{when(p.updated_at)}</TD>
                <TD>
                  <Link href={`/settings/policies/${p.kind}`} className="text-sm font-medium underline">
                    {p.exists ? "Edit" : "Write"}
                    <span className="sr-only"> {p.label}</span>
                  </Link>
                </TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : (
        <p className="text-sm text-muted-foreground">Loading…</p>
      )}
    </div>
  );
}

export function PolicyEditScreen({ kind }: { kind: string }) {
  const list = useQuery({ queryKey: LIST, queryFn: async ({ signal }) => (await adminApi.policiesList({ signal })).data });
  const summary = list.data?.find((p) => p.kind === kind);
  const detail = useQuery({
    queryKey: detailKey(kind),
    enabled: !!summary?.exists,
    queryFn: async ({ signal }) => (await adminApi.policiesRetrieve(kind, { signal })).data,
  });
  if (list.data && !summary) return <Alert variant="destructive">No such policy.</Alert>;
  const ready = summary && (!summary.exists || detail.data);
  return (
    <div className="grid gap-6">
      <PageHeader
        title={summary?.label ?? "Policy"}
        description="Write in plain text. Use a blank line between paragraphs, # for a heading, ## for a smaller heading, - for a list item and [text](https://…) for a link."
        actions={
          <Link href="/settings/policies" className="text-sm underline">
            All policies
          </Link>
        }
      />
      {ready && summary ? <PolicyEditor key={kind} kind={kind} label={summary.label} initial={detail.data ?? null} /> : <p className="text-sm text-muted-foreground">Loading…</p>}
    </div>
  );
}

function PolicyEditor({ kind, label, initial }: { kind: string; label: string; initial: adminApi.Policy | null }) {
  const qc = useQueryClient();
  const { me } = useSession();
  const canEdit = me.permissions.includes("policies.policy.edit");
  const canPublish = me.permissions.includes("policies.policy.publish");
  const [title, setTitle] = useState(initial?.title ?? label);
  const [body, setBody] = useState(initial?.body ?? "");
  const [current, setCurrent] = useState<adminApi.Policy | null>(initial);
  const [notice, setNotice] = useState<string | null>(null);
  const dirty = title !== (current?.title ?? label) || body !== (current?.body ?? "");
  const left = Array.from(new Set(Array.from(body.matchAll(/\[\[([^\]]{1,80})\]\]/g), (m) => (m[1] ?? "").trim())));

  const stored = (p: adminApi.Policy, message: string) => {
    setCurrent(p);
    setTitle(p.title);
    setBody(p.body);
    setNotice(message);
    qc.setQueryData(detailKey(kind), p);
    void qc.invalidateQueries({ queryKey: LIST });
  };
  const template = useMutation({
    mutationFn: async () => (await adminApi.policiesTemplateRetrieve(kind)).data,
    onSuccess: (t) => {
      setTitle(t.title);
      setBody(t.body);
      setNotice("Template loaded. Fill in every [[...]] detail, then save.");
    },
  });
  const save = useMutation({
    mutationFn: async () => (await adminApi.policiesUpdate(kind, { title, body })).data,
    onSuccess: (p) => stored(p, "Policy saved."),
  });
  const publish = useMutation({
    mutationFn: async (published: boolean) => (await adminApi.policiesPublishCreate(kind, { published })).data,
    onSuccess: (p) => stored(p, p.published ? "Policy published. It is now linked from your store." : "Policy unpublished."),
  });
  const errs = { ...fieldErrors(save.error), ...fieldErrors(publish.error) };
  const error = save.error ?? publish.error ?? template.error;

  return (
    <div className="grid items-start gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            Edit
            {current?.published ? <Badge tone="success">Published</Badge> : current ? <Badge tone="neutral">Draft</Badge> : <Badge tone="neutral">Not saved yet</Badge>}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              setNotice(null);
              publish.reset();
              template.reset();
              save.mutate();
            }}
          >
            {error ? <Alert variant="destructive">{errText(error)}</Alert> : null}
            {notice && !error ? <Alert variant="success">{notice}</Alert> : null}
            <Field label="Title" htmlFor="policy-title" error={errs.title}>
              <Input id="policy-title" value={title} maxLength={120} disabled={!canEdit} onChange={(e) => setTitle(e.target.value)} />
            </Field>
            <Field label="Text" htmlFor="policy-body" error={errs.body} hint={left.length ? `Still to fill in: ${left.join(", ")}` : undefined}>
              <Textarea id="policy-body" rows={22} className="font-mono text-sm" value={body} disabled={!canEdit} onChange={(e) => setBody(e.target.value)} />
            </Field>
            {canEdit ? (
              <div className="flex flex-wrap gap-2">
                <Button type="submit" disabled={save.isPending || !dirty}>
                  {save.isPending ? "Saving…" : "Save"}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  disabled={template.isPending}
                  onClick={() => {
                    if (body.trim() && !window.confirm("Replace the current text with the template?")) return;
                    setNotice(null);
                    save.reset();
                    publish.reset();
                    template.mutate();
                  }}
                >
                  Start from the template
                </Button>
              </div>
            ) : null}
          </form>
        </CardContent>
      </Card>
      <div className="grid gap-4">
        {canPublish && current ? (
          <Card>
            <CardContent className="flex flex-wrap items-center justify-between gap-3 pt-6">
              <p className="text-sm text-muted-foreground">
                {current.published ? `Published ${when(current.published_at)}.` : dirty ? "Save your changes before publishing." : "Not visible to customers yet."}
              </p>
              {current.published ? (
                <Button variant="outline" disabled={publish.isPending} onClick={() => { save.reset(); publish.mutate(false); }}>
                  Unpublish
                </Button>
              ) : (
                <Button disabled={publish.isPending || dirty} onClick={() => { save.reset(); publish.mutate(true); }}>
                  Publish
                </Button>
              )}
            </CardContent>
          </Card>
        ) : null}
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Preview</CardTitle>
          </CardHeader>
          <CardContent>
            <h2 className="mb-3 text-2xl font-bold">{title}</h2>
            {body.trim() ? <PolicyText body={body} /> : <p className="text-sm text-muted-foreground">Nothing written yet.</p>}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
