"use client";

import { ApiError } from "@platform/api-client/http";
import { type SettingItem, useSettingsList, useSettingsPartialUpdate } from "@platform/api-client/platform";
import { Alert, Button, Card, CardContent, FormField, PageHeader } from "@platform/ui";
import { useEffect, useState } from "react";

import { useInvalidatePrefix } from "@/lib/queries";

export function SettingsPage() {
  const list = useSettingsList();
  const save = useSettingsPartialUpdate();
  const invalidate = useInvalidatePrefix();
  const [values, setValues] = useState<Record<string, unknown>>({});

  useEffect(() => {
    if (list.data) setValues(Object.fromEntries(list.data.data.map((s) => [s.key, s.value])));
  }, [list.data]);

  if (list.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (list.isError) return <Alert variant="destructive">{list.error.message}</Alert>;
  const fields = save.error instanceof ApiError ? save.error.fields : {};

  const input = (s: SettingItem) => {
    const id = `setting-${s.key}`;
    if (s.kind === "boolean") {
      return (
        <label key={s.key} htmlFor={id} className="flex items-start gap-3 text-sm">
          <input id={id} type="checkbox" className="mt-1" checked={Boolean(values[s.key])} onChange={(e) => setValues({ ...values, [s.key]: e.target.checked })} />
          <span>
            <span className="font-medium">{s.label}</span>
            <span className="block text-muted-foreground">{s.description}</span>
            {fields[s.key] ? <span className="block text-destructive">{fields[s.key]!.join(" ")}</span> : null}
          </span>
        </label>
      );
    }
    return (
      <FormField
        key={s.key}
        id={id}
        name={s.key}
        label={s.label}
        hint={s.description}
        type={s.kind === "integer" ? "number" : s.kind === "email" ? "email" : "text"}
        value={String(values[s.key] ?? "")}
        error={fields[s.key]?.join(" ")}
        onChange={(e) =>
          setValues({ ...values, [s.key]: s.kind === "integer" ? Number(e.target.value) : e.target.value })
        }
      />
    );
  };

  return (
    <div className="max-w-2xl">
      <PageHeader title="Platform settings" description="Changes are recorded in the audit log." />
      <Card>
        <CardContent className="pt-6">
          <form
            className="grid gap-5"
            onSubmit={async (e) => {
              e.preventDefault();
              await save.mutateAsync({ data: values }).then(() => invalidate("/api/v1/platform/settings"), () => undefined);
            }}
          >
            {save.isSuccess ? <Alert variant="success">Settings saved.</Alert> : null}
            {save.error && !Object.keys(fields).length ? <Alert variant="destructive">{save.error.message}</Alert> : null}
            {list.data.data.map(input)}
            <Button type="submit" disabled={save.isPending}>Save settings</Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
