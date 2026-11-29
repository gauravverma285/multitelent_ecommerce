"use client";

import { ApiError } from "@platform/api-client/http";
import {
  useAnnouncementsCreate,
  useAnnouncementsDestroy,
  useAnnouncementsList,
  useAnnouncementsPublishCreate,
  useAnnouncementsUnpublishCreate,
  usePlansList,
} from "@platform/api-client/platform";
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
  Select,
  Textarea,
} from "@platform/ui";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { STATUS_TONE, formatDateTime, fromLocalInput, toLocalInput } from "@/lib/format";
import { useInvalidatePrefix } from "@/lib/queries";

const PREFIX = "/api/v1/platform/announcements";

export function AnnouncementsPage() {
  const { me } = useSession();
  const list = useAnnouncementsList();
  const invalidate = useInvalidatePrefix();
  const publish = useAnnouncementsPublishCreate();
  const unpublish = useAnnouncementsUnpublishCreate();
  const destroy = useAnnouncementsDestroy();
  const [creating, setCreating] = useState(false);
  const canPublish = me.permissions.includes("platform.announcement.publish");
  const items = list.data?.data.results ?? [];
  const refresh = () => invalidate(PREFIX);

  return (
    <div className="grid gap-6">
      <PageHeader
        title="Announcements"
        description="Messages shown to store staff in their admin."
        actions={
          me.permissions.includes("platform.announcement.create") ? (
            <Button onClick={() => setCreating(true)}>New announcement</Button>
          ) : null
        }
      />
      {creating ? <AnnouncementForm onClose={() => setCreating(false)} /> : null}
      {list.isError ? <Alert variant="destructive">{list.error.message}</Alert> : null}
      {!list.isPending && items.length === 0 ? <EmptyState>No announcements yet.</EmptyState> : null}
      <div className="grid gap-3">
        {items.map((a) => (
          <Card key={a.id}>
            <CardHeader className="pb-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle className="text-base">
                  {a.title}{" "}
                  <Badge tone={STATUS_TONE[a.severity ?? "info"] ?? "info"}>{a.severity}</Badge>{" "}
                  {a.is_published ? <Badge tone="success">published</Badge> : <Badge>draft</Badge>}
                </CardTitle>
                <div className="flex gap-2">
                  {canPublish ? (
                    a.is_published ? (
                      <Button size="sm" variant="outline" onClick={() => unpublish.mutateAsync({ id: a.id }).then(refresh)}>
                        Unpublish
                      </Button>
                    ) : (
                      <Button size="sm" onClick={() => publish.mutateAsync({ id: a.id }).then(refresh)}>
                        Publish
                      </Button>
                    )
                  ) : null}
                  {me.permissions.includes("platform.announcement.delete") ? (
                    <Button size="sm" variant="ghost" onClick={() => destroy.mutateAsync({ id: a.id }).then(refresh)}>
                      Delete
                    </Button>
                  ) : null}
                </div>
              </div>
              <p className="text-xs text-muted-foreground">
                {a.audience === "plans" ? `Plans: ${(a.plans ?? []).join(", ")}` : "All stores"} · from{" "}
                {formatDateTime(a.starts_at)}
                {a.ends_at ? ` until ${formatDateTime(a.ends_at)}` : ""}
              </p>
            </CardHeader>
            <CardContent>
              <p className="whitespace-pre-line text-sm">{a.body}</p>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}

function AnnouncementForm({ onClose }: { onClose: () => void }) {
  const plans = usePlansList();
  const create = useAnnouncementsCreate();
  const invalidate = useInvalidatePrefix();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [severity, setSeverity] = useState<"info" | "warning" | "critical">("info");
  const [audience, setAudience] = useState<"all" | "plans">("all");
  const [planCodes, setPlanCodes] = useState<string[]>([]);
  const [startsAt, setStartsAt] = useState(toLocalInput(new Date().toISOString()));
  const [endsAt, setEndsAt] = useState("");
  const fields = create.error instanceof ApiError ? create.error.fields : {};

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">New announcement</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            await create
              .mutateAsync({
                data: {
                  title, body, severity, audience, plans: audience === "plans" ? planCodes : [],
                  starts_at: fromLocalInput(startsAt) ?? new Date().toISOString(),
                  ends_at: fromLocalInput(endsAt),
                },
              })
              .then(async () => {
                await invalidate(PREFIX);
                onClose();
              }, () => undefined);
          }}
        >
          {create.error && !Object.keys(fields).length ? <Alert variant="destructive">{create.error.message}</Alert> : null}
          <FormField label="Title" name="title" value={title} onChange={(e) => setTitle(e.target.value)} error={fields.title?.join(" ")} />
          <Field label="Message (plain text)" htmlFor="body" error={fields.body?.join(" ")}>
            <Textarea id="body" value={body} onChange={(e) => setBody(e.target.value)} maxLength={5000} />
          </Field>
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Severity" htmlFor="severity">
              <Select id="severity" value={severity} onChange={(e) => setSeverity(e.target.value as typeof severity)}>
                <option value="info">Information</option>
                <option value="warning">Warning</option>
                <option value="critical">Critical</option>
              </Select>
            </Field>
            <Field label="Audience" htmlFor="audience" error={fields.plans?.join(" ")}>
              <Select id="audience" value={audience} onChange={(e) => setAudience(e.target.value as typeof audience)}>
                <option value="all">All stores</option>
                <option value="plans">Stores on selected plans</option>
              </Select>
            </Field>
          </div>
          {audience === "plans" ? (
            <fieldset className="flex flex-wrap gap-4 text-sm">
              <legend className="mb-1 text-sm font-medium">Plans</legend>
              {(plans.data?.data ?? []).map((p) => (
                <label key={p.id} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={planCodes.includes(p.code)}
                    onChange={(e) => setPlanCodes(e.target.checked ? [...planCodes, p.code] : planCodes.filter((c) => c !== p.code))}
                  />
                  {p.name}
                </label>
              ))}
            </fieldset>
          ) : null}
          <div className="grid gap-4 md:grid-cols-2">
            <FormField label="Starts" name="starts_at" type="datetime-local" value={startsAt} onChange={(e) => setStartsAt(e.target.value)} error={fields.starts_at?.join(" ")} />
            <FormField label="Ends (optional)" name="ends_at" type="datetime-local" value={endsAt} onChange={(e) => setEndsAt(e.target.value)} error={fields.ends_at?.join(" ")} />
          </div>
          <p className="text-xs text-muted-foreground">Saved as a draft. Publish it from the list when ready.</p>
          <div className="flex gap-2">
            <Button type="submit" disabled={create.isPending}>Save draft</Button>
            <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
