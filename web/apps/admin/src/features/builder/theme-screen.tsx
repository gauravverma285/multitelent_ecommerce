"use client";

import { ApiError } from "@platform/api-client/http";
import { PageView, type Theme, fontStylesheetUrl } from "@platform/sections";
import { Alert, Button, Card, CardContent, PageHeader } from "@platform/ui";
import Link from "next/link";
import { useMemo, useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import { useBuilderMutations, useBuilderSchema, useTheme } from "./api";
import { SettingsForm } from "./field-input";
import { type BuilderSchema, createSection } from "./model";

export function ThemeScreen() {
  const schema = useBuilderSchema();
  const theme = useTheme();
  if (schema.isPending || theme.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (schema.isError) return <Alert variant="destructive">{schema.error.message}</Alert>;
  if (theme.isError) return <Alert variant="destructive">{theme.error.message}</Alert>;
  return (
    <ThemeEditor
      schema={schema.data}
      initial={theme.data.draft as Record<string, unknown>}
      publishedAt={theme.data.published_at ?? null}
    />
  );
}

function ThemeEditor({
  schema,
  initial,
  publishedAt,
}: {
  schema: BuilderSchema;
  initial: Record<string, unknown>;
  publishedAt: string | null;
}) {
  const { me } = useSession();
  const mut = useBuilderMutations();
  const [draft, setDraft] = useState<Record<string, unknown>>(initial);
  const canEdit = me.permissions.includes("builder.theme.edit");

  const preview = useMemo(
    () => ({
      sections: ["hero_banner", "rich_text"].map((t) => createSection(schema.types.find((x) => x.type === t)!, schema)),
    }),
    [schema],
  );
  const err = mut.saveTheme.error ?? mut.publishTheme.error;
  const fonts = fontStylesheetUrl(draft as Partial<Theme>);

  return (
    <div className="grid gap-6">
      {fonts ? <link rel="stylesheet" href={fonts} precedence="default" /> : null}
      <div>
        <Link href="/builder" className="text-sm text-muted-foreground underline">← Online store</Link>
        <PageHeader
          title="Theme"
          description={publishedAt ? `Last published ${formatDateTime(publishedAt)}` : "Not published yet"}
          actions={
            canEdit ? (
              <>
                <Button variant="outline" disabled={mut.saveTheme.isPending} onClick={() => mut.saveTheme.mutate(draft as unknown as Theme)}>
                  Save draft
                </Button>
                <Button
                  disabled={mut.publishTheme.isPending}
                  onClick={() => mut.saveTheme.mutateAsync(draft as unknown as Theme).then(() => mut.publishTheme.mutateAsync()).catch(() => undefined)}
                >
                  Publish theme
                </Button>
              </>
            ) : null
          }
        />
      </div>
      {err ? <Alert variant="destructive">{err instanceof ApiError ? (Object.values(err.fields)[0]?.join(" ") ?? err.message) : "Failed"}</Alert> : null}
      {mut.publishTheme.isSuccess ? <Alert variant="success">Theme published.</Alert> : null}
      <div className="grid gap-6 lg:grid-cols-[360px_1fr]">
        <Card>
          <CardContent className="pt-6">
            <fieldset disabled={!canEdit}>
              <SettingsForm fields={schema.theme_fields} values={draft} idPrefix="theme" onChange={setDraft} />
            </fieldset>
          </CardContent>
        </Card>
        <div className="overflow-hidden rounded-lg border border-border bg-white">
          <PageView content={preview} theme={draft as Partial<Theme>} ctx={{ storeName: me.tenant?.name ?? "Store", editing: true }} />
        </div>
      </div>
    </div>
  );
}
