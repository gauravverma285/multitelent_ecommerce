"use client";

import { ApiError } from "@platform/api-client/http";
import * as platformApi from "@platform/api-client/platform";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Field,
  FormField,
  PageHeader,
  Textarea,
} from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";

const KEY = ["/api/v1/platform/templates"];

function errorText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? `${f[0]}: ${f[1].join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Failed";
}

export function TemplatesPage() {
  const { me } = useSession();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: KEY, queryFn: async ({ signal }) => (await platformApi.templatesList({ signal })).data });
  const [editing, setEditing] = useState<platformApi.Template | "new" | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: KEY });
  const toggle = useMutation({
    mutationFn: (t: platformApi.Template) =>
      t.is_published ? platformApi.templatesUnpublishCreate(t.id) : platformApi.templatesPublishCreate(t.id),
    onSuccess: refresh,
  });
  const can = (p: string) => me.permissions.includes(p);
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Store templates"
        description="Stores can apply a published template to their drafts. Updating a template never changes stores that already used it."
        actions={can("platform.template.create") ? <Button onClick={() => setEditing("new")}>New template</Button> : null}
      />
      {editing ? <TemplateEditor key={editing === "new" ? "new" : editing.id} template={editing === "new" ? null : editing} onClose={() => { setEditing(null); void refresh(); }} /> : null}
      {list.isError ? <Alert variant="destructive">{list.error.message}</Alert> : null}
      {list.data && list.data.length === 0 ? <EmptyState>No templates yet.</EmptyState> : null}
      {(list.data ?? []).map((t) => (
        <Card key={t.id}>
          <CardContent className="flex flex-wrap items-center justify-between gap-3 pt-6">
            <div>
              <span className="font-medium">{t.name}</span>{" "}
              <Badge tone={t.is_published ? "success" : "neutral"}>{t.is_published ? "published" : "draft"}</Badge>{" "}
              <Badge>v{t.version}</Badge>
              <p className="text-xs text-muted-foreground">{t.code} · {(t.content as { pages?: unknown[] }).pages?.length ?? 0} pages</p>
            </div>
            <div className="flex gap-2">
              {can("platform.template.publish") ? (
                <Button size="sm" variant="outline" disabled={toggle.isPending} onClick={() => toggle.mutate(t)}>
                  {t.is_published ? "Unpublish" : "Publish"}
                </Button>
              ) : null}
              {can("platform.template.edit") ? <Button size="sm" onClick={() => setEditing(t)}>Edit</Button> : null}
            </div>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

function TemplateEditor({ template, onClose }: { template: platformApi.Template | null; onClose: () => void }) {
  const [code, setCode] = useState(template?.code ?? "");
  const [name, setName] = useState(template?.name ?? "");
  const [description, setDescription] = useState(template?.description ?? "");
  const [json, setJson] = useState(template ? JSON.stringify(template.content, null, 2) : "");
  const [parseError, setParseError] = useState<string | null>(null);
  const starter = useMutation({ mutationFn: async () => (await platformApi.templatesStarterRetrieve()).data });
  const save = useMutation({
    mutationFn: async (content: unknown): Promise<void> => {
      if (template) await platformApi.templatesPartialUpdate(template.id, { name, description, content });
      else await platformApi.templatesCreate({ code, name, description, content });
    },
  });
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">{template ? `Edit ${template.name}` : "New template"}</CardTitle></CardHeader>
      <CardContent>
        <form
          className="grid gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            let content: unknown;
            try {
              content = JSON.parse(json);
              setParseError(null);
            } catch (err) {
              setParseError(err instanceof Error ? err.message : "Invalid JSON");
              return;
            }
            await save.mutateAsync(content).then(onClose, () => undefined);
          }}
        >
          {parseError ? <Alert variant="destructive">JSON: {parseError}</Alert> : null}
          {save.error ? <Alert variant="destructive">{errorText(save.error)}</Alert> : null}
          <div className="grid gap-4 md:grid-cols-3">
            <FormField label="Code" name="tpl-code" value={code} disabled={Boolean(template)} onChange={(e) => setCode(e.target.value)} />
            <FormField label="Name" name="tpl-name" value={name} onChange={(e) => setName(e.target.value)} />
            <FormField label="Description" name="tpl-description" value={description} onChange={(e) => setDescription(e.target.value)} />
          </div>
          <Field label="Content (theme + pages, validated by the server)" htmlFor="tpl-content">
            <Textarea id="tpl-content" className="min-h-80 font-mono text-xs" value={json} onChange={(e) => setJson(e.target.value)} />
          </Field>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={save.isPending || !name || (!template && !code)}>Save template</Button>
            <Button type="button" variant="outline" disabled={starter.isPending}
              onClick={() => starter.mutateAsync().then((c) => setJson(JSON.stringify(c, null, 2)), () => undefined)}>
              Load starter content
            </Button>
            <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

export function SectionTypesPage() {
  const qc = useQueryClient();
  const key = ["/api/v1/platform/section-types"];
  const list = useQuery({ queryKey: key, queryFn: async ({ signal }) => (await platformApi.sectionTypesList({ signal })).data });
  const toggle = useMutation({
    mutationFn: (v: { type: string; is_enabled: boolean }) => platformApi.sectionTypesPartialUpdate(v.type, { is_enabled: v.is_enabled }),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });
  return (
    <div className="grid max-w-3xl gap-6">
      <PageHeader
        title="Section types"
        description="Disabled types disappear from every store's builder and cannot be saved or published. Existing pages keep working until they are edited."
      />
      {toggle.error ? <Alert variant="destructive">{toggle.error.message}</Alert> : null}
      <div className="grid gap-2">
        {(list.data ?? []).map((t) => (
          <label key={t.type} className="flex items-center justify-between rounded-md border border-border px-3 py-2 text-sm">
            <span>
              {t.label} <span className="text-xs text-muted-foreground">· {t.category} · v{t.version}</span>
            </span>
            <input
              type="checkbox"
              aria-label={`Enable ${t.label}`}
              checked={t.is_enabled}
              disabled={toggle.isPending}
              onChange={(e) => toggle.mutate({ type: t.type, is_enabled: e.target.checked })}
            />
          </label>
        ))}
      </div>
    </div>
  );
}
