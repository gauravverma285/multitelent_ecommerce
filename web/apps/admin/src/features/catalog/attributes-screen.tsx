"use client";

import type * as adminApi from "@platform/api-client/admin";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";

import { type Attribute, errorText, useAttributes, useCatalogMutations } from "./api";
import { AttributeInput } from "./attribute-input";
import { CatalogNav } from "./catalog-nav";

export const TYPES: { value: string; label: string }[] = [
  { value: "text", label: "Text" },
  { value: "number", label: "Number" },
  { value: "dropdown", label: "Dropdown" },
  { value: "multi_select", label: "Multi-select" },
  { value: "boolean", label: "Yes / no" },
  { value: "date", label: "Date" },
  { value: "image", label: "Image" },
  { value: "file", label: "File (PDF)" },
  { value: "color", label: "Color" },
  { value: "measurement", label: "Measurement" },
  { value: "range", label: "Range" },
];

/** Which flags each type supports (mirrors the server rules, so the form can explain them). */
const FLAG_TYPES: Record<string, string[]> = {
  is_variant: ["dropdown"],
  is_filterable: ["dropdown", "multi_select", "boolean", "number"],
  is_searchable: ["text", "dropdown", "multi_select"],
};

const FLAGS: { key: keyof FlagState; label: string; hint: string }[] = [
  { key: "is_required", label: "Required", hint: "Active products must have a value." },
  { key: "is_variant", label: "Variant attribute", hint: "Products can have one variant per option (dropdowns only)." },
  { key: "is_filterable", label: "Filterable", hint: "Shoppers can filter by it." },
  { key: "is_searchable", label: "Searchable", hint: "Included in product search." },
  { key: "is_specification", label: "Show in specifications", hint: "Listed on the product page." },
  { key: "is_global", label: "All products", hint: "Applies to every product, whatever its category." },
];

type FlagState = Pick<adminApi.Attribute, "is_required" | "is_variant" | "is_filterable" | "is_searchable" | "is_specification" | "is_global">;
type OptionRow = { key: string; value: string; label: string; swatch: string; saved: boolean };

export function AttributesScreen() {
  const { me } = useSession();
  const attrs = useAttributes();
  const [editing, setEditing] = useState<Attribute | "new" | null>(null);
  const can = (p: string) => me.permissions.includes(p);
  return (
    <div className="grid gap-6">
      <CatalogNav />
      <PageHeader
        title="Attributes"
        description="Define the details your products share (material, size, color…). Assign them to categories; sub-categories inherit them."
        actions={can("catalog.attribute.create") ? <Button onClick={() => setEditing("new")}>New attribute</Button> : null}
      />
      {editing ? (
        <AttributeForm key={editing === "new" ? "new" : editing.id} attr={editing === "new" ? null : editing} onDone={() => setEditing(null)} />
      ) : null}
      {attrs.isError ? <Alert variant="destructive">{attrs.error.message}</Alert> : null}
      {attrs.data && attrs.data.length === 0 ? <EmptyState>No attributes yet.</EmptyState> : null}
      {attrs.data && attrs.data.length > 0 ? (
        <Table>
          <THead>
            <tr><TH>Name</TH><TH>Code</TH><TH>Type</TH><TH>Settings</TH><TH><span className="sr-only">Actions</span></TH></tr>
          </THead>
          <tbody>
            {attrs.data.map((a) => (
              <tr key={a.id}>
                <TD className="font-medium">{a.name}</TD>
                <TD><code className="text-xs">{a.code}</code></TD>
                <TD>{TYPES.find((t) => t.value === a.type)?.label ?? a.type}{a.options?.length ? ` · ${a.options.length} options` : ""}</TD>
                <TD className="flex flex-wrap gap-1">
                  {a.is_required ? <Badge tone="warning">required</Badge> : null}
                  {a.is_variant ? <Badge tone="info">variant</Badge> : null}
                  {a.is_filterable ? <Badge>filter</Badge> : null}
                  {a.is_searchable ? <Badge>search</Badge> : null}
                  {a.is_global ? <Badge>all products</Badge> : null}
                </TD>
                <TD className="text-right">
                  {can("catalog.attribute.edit") ? <Button size="sm" variant="outline" onClick={() => setEditing(a)}>Edit</Button> : null}
                </TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </div>
  );
}

let rowSeq = 0;
const rowKey = () => `o${rowSeq++}`;

function AttributeForm({ attr, onDone }: { attr: Attribute | null; onDone: () => void }) {
  const { me } = useSession();
  const mut = useCatalogMutations();
  const [name, setName] = useState(attr?.name ?? "");
  const [code, setCode] = useState(attr?.code ?? "");
  const [type, setType] = useState(attr?.type ?? "text");
  const [helpText, setHelpText] = useState(attr?.help_text ?? "");
  const [units, setUnits] = useState(((attr?.units as string[] | undefined) ?? []).join(", "));
  const [flags, setFlags] = useState<FlagState>({
    is_required: attr?.is_required ?? false,
    is_variant: attr?.is_variant ?? false,
    is_filterable: attr?.is_filterable ?? false,
    is_searchable: attr?.is_searchable ?? false,
    is_specification: attr?.is_specification ?? true,
    is_global: attr?.is_global ?? false,
  });
  const [options, setOptions] = useState<OptionRow[]>(
    ((attr?.options ?? []) as unknown as { value: string; label: string; swatch: string }[]).map((o) => ({ ...o, key: rowKey(), saved: true })),
  );
  const [defaultValue, setDefaultValue] = useState<unknown>(attr?.default_value ?? undefined);
  const hasOptions = type === "dropdown" || type === "multi_select";
  const allowed = (flag: string) => !FLAG_TYPES[flag] || FLAG_TYPES[flag]!.includes(type);

  const preview: Attribute = {
    ...(attr ?? ({} as Attribute)),
    type: type as Attribute["type"],
    name: name || "Default",
    units: units.split(",").map((u) => u.trim()).filter(Boolean),
    options: options.filter((o) => o.label).map((o) => ({ value: o.value || o.label.toLowerCase().replace(/[^a-z0-9]+/g, "-"), label: o.label, swatch: o.swatch })),
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const data: adminApi.AttributeWriteRequest = {
      name,
      help_text: helpText,
      ...Object.fromEntries(Object.entries(flags).map(([k, v]) => [k, allowed(k) ? v : false])),
      ...(attr ? {} : { code, type: type as adminApi.AttributeWriteRequest["type"] }),
      ...(type === "measurement" ? { units: preview.units as string[] } : {}),
      ...(hasOptions ? { options: options.filter((o) => o.label).map((o) => ({ value: o.value, label: o.label, swatch: o.swatch })) } : {}),
      default_value: defaultValue === undefined || defaultValue === "" ? null : defaultValue,
    };
    await mut.saveAttribute.mutateAsync({ id: attr?.id ?? null, data }).then(onDone, () => undefined);
  };

  const moveOption = (i: number, d: -1 | 1) =>
    setOptions((rows) => {
      const next = [...rows];
      const j = i + d;
      if (j < 0 || j >= next.length) return rows;
      [next[i], next[j]] = [next[j]!, next[i]!];
      return next;
    });

  return (
    <Card>
      <CardHeader><CardTitle className="text-base">{attr ? `Edit ${attr.name}` : "New attribute"}</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-5" onSubmit={submit}>
          {mut.saveAttribute.error ? <Alert variant="destructive">{errorText(mut.saveAttribute.error)}</Alert> : null}
          <div className="grid gap-4 md:grid-cols-3">
            <FormField label="Name" name="attr-name" value={name} required onChange={(e) => setName(e.target.value)} />
            <FormField label="Code" name="attr-code" value={code} disabled={Boolean(attr)} hint="Used in filters and the API. Leave empty to derive from the name." onChange={(e) => setCode(e.target.value)} />
            <Field label="Type" htmlFor="attr-type">
              <Select id="attr-type" value={type} disabled={Boolean(attr)} onChange={(e) => { setType(e.target.value as typeof type); setDefaultValue(undefined); }}>
                {TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </Select>
            </Field>
          </div>
          <fieldset className="grid gap-2 md:grid-cols-3">
            <legend className="mb-1 text-sm font-medium">Settings</legend>
            {FLAGS.map((f) => (
              <label key={f.key} className={`flex items-start gap-2 text-sm ${allowed(f.key) ? "" : "opacity-50"}`}>
                <input type="checkbox" className="mt-1" disabled={!allowed(f.key)} checked={allowed(f.key) && Boolean(flags[f.key])}
                  onChange={(e) => setFlags((s) => ({ ...s, [f.key]: e.target.checked }))} />
                <span>{f.label}<span className="block text-xs text-muted-foreground">{f.hint}</span></span>
              </label>
            ))}
          </fieldset>
          {type === "measurement" ? (
            <FormField label="Units" name="attr-units" value={units} hint="Comma-separated, e.g. cm, m" onChange={(e) => setUnits(e.target.value)} />
          ) : null}
          {hasOptions ? (
            <div className="grid gap-2">
              <span className="text-sm font-medium">Options</span>
              {options.map((o, i) => (
                <div key={o.key} className="flex flex-wrap items-center gap-2">
                  <Input aria-label={`Option ${i + 1} label`} className="w-48" value={o.label} onChange={(e) => setOptions((r) => r.map((x) => (x.key === o.key ? { ...x, label: e.target.value } : x)))} />
                  <Input aria-label={`Option ${i + 1} value`} className="w-36" placeholder="auto" disabled={o.saved} value={o.value} onChange={(e) => setOptions((r) => r.map((x) => (x.key === o.key ? { ...x, value: e.target.value } : x)))} />
                  <input type="color" aria-label={`Option ${i + 1} swatch`} value={o.swatch || "#ffffff"} onChange={(e) => setOptions((r) => r.map((x) => (x.key === o.key ? { ...x, swatch: e.target.value } : x)))} className="h-9 w-10 rounded border border-input" />
                  {o.swatch ? <Button type="button" size="sm" variant="ghost" onClick={() => setOptions((r) => r.map((x) => (x.key === o.key ? { ...x, swatch: "" } : x)))}>No swatch</Button> : null}
                  <Button type="button" size="sm" variant="ghost" aria-label={`Move option ${i + 1} up`} disabled={i === 0} onClick={() => moveOption(i, -1)}>↑</Button>
                  <Button type="button" size="sm" variant="ghost" aria-label={`Move option ${i + 1} down`} disabled={i === options.length - 1} onClick={() => moveOption(i, 1)}>↓</Button>
                  <Button type="button" size="sm" variant="ghost" aria-label={`Remove option ${i + 1}`} onClick={() => setOptions((r) => r.filter((x) => x.key !== o.key))}>✕</Button>
                </div>
              ))}
              <div><Button type="button" size="sm" variant="outline" onClick={() => setOptions((r) => [...r, { key: rowKey(), value: "", label: "", swatch: "", saved: false }])}>+ Add option</Button></div>
            </div>
          ) : null}
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Default value" htmlFor="attr-default" hint="Filled in for new products when no value is given.">
              <AttributeInput attr={preview} id="attr-default" value={defaultValue} onChange={setDefaultValue} />
            </Field>
            <FormField label="Help text" name="attr-help" value={helpText} onChange={(e) => setHelpText(e.target.value)} />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={mut.saveAttribute.isPending || !name}>Save attribute</Button>
            <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
            {attr && me.permissions.includes("catalog.attribute.delete") ? (
              <Button type="button" variant="outline" className="ml-auto" disabled={mut.deleteAttribute.isPending}
                onClick={() => { if (window.confirm(`Delete ${attr.name}?`)) void mut.deleteAttribute.mutateAsync(attr.id).then(onDone, () => undefined); }}>
                Delete
              </Button>
            ) : null}
          </div>
          {mut.deleteAttribute.error ? <Alert variant="destructive">{errorText(mut.deleteAttribute.error)}</Alert> : null}
        </form>
      </CardContent>
    </Card>
  );
}
