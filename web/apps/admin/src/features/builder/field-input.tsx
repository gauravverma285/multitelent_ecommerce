"use client";

import { Button, Input, Select, Textarea } from "@platform/ui";

import { ImageField } from "./media-picker";
import { type FieldDef, defaultsFor, moveItem } from "./model";

type Values = Record<string, unknown>;

/** Video values are stored normalised ("youtube:ID"); show them back as links. */
function videoToLink(value: string): string {
  const [provider, ...rest] = value.split(":");
  const id = rest.join(":");
  if (provider === "youtube") return `https://www.youtube.com/watch?v=${id}`;
  if (provider === "vimeo") return `https://vimeo.com/${id}`;
  if (provider === "mp4") return id;
  return value;
}

function FieldControl({
  field,
  value,
  onChange,
  id,
}: {
  field: FieldDef;
  value: unknown;
  onChange: (v: unknown) => void;
  id: string;
}) {
  switch (field.kind) {
    case "textarea":
      return <Textarea id={id} value={String(value ?? "")} maxLength={field.max_length} onChange={(e) => onChange(e.target.value)} />;
    case "number":
      return (
        <Input
          id={id}
          type="number"
          min={field.minimum}
          max={field.maximum}
          value={typeof value === "number" ? value : Number(field.default ?? 0)}
          onChange={(e) => onChange(e.target.value === "" ? field.minimum ?? 0 : Number(e.target.value))}
        />
      );
    case "select":
      return (
        <Select id={id} value={String(value ?? field.default ?? "")} onChange={(e) => onChange(e.target.value)}>
          {(field.options ?? []).map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
      );
    case "multiselect": {
      const current = Array.isArray(value) ? (value as string[]) : [];
      return (
        <div className="flex flex-wrap gap-3 text-sm" id={id}>
          {(field.options ?? []).map((o) => (
            <label key={o.value} className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={current.includes(o.value)}
                onChange={(e) => onChange(e.target.checked ? [...current, o.value] : current.filter((x) => x !== o.value))}
              />
              {o.label}
            </label>
          ))}
        </div>
      );
    }
    case "boolean":
      return (
        <label className="flex items-center gap-2 text-sm">
          <input id={id} type="checkbox" checked={value === true} onChange={(e) => onChange(e.target.checked)} />
          {field.label}
        </label>
      );
    case "color":
      return (
        <div className="flex items-center gap-2">
          <input
            type="color"
            aria-label={`${field.label} picker`}
            value={typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value) ? value : "#ffffff"}
            onChange={(e) => onChange(e.target.value)}
            className="h-9 w-12 cursor-pointer rounded border border-border"
          />
          <Input id={id} value={String(value ?? "")} placeholder="#rrggbb" onChange={(e) => onChange(e.target.value)} />
          {value ? (
            <Button type="button" size="sm" variant="ghost" onClick={() => onChange("")}>
              Clear
            </Button>
          ) : null}
        </div>
      );
    case "image":
      return <ImageField id={id} value={String(value ?? "")} onChange={onChange} />;
    case "video":
      return (
        <Input
          id={id}
          value={videoToLink(String(value ?? ""))}
          placeholder="https://www.youtube.com/watch?v=…"
          onChange={(e) => onChange(e.target.value)}
        />
      );
    case "list":
      return <ListControl field={field} value={value} onChange={onChange} />;
    default:
      return (
        <Input
          id={id}
          value={String(value ?? "")}
          maxLength={field.max_length}
          placeholder={field.kind === "url" ? "/page or https://…" : undefined}
          onChange={(e) => onChange(e.target.value)}
        />
      );
  }
}

function ListControl({ field, value, onChange }: { field: FieldDef; value: unknown; onChange: (v: unknown) => void }) {
  const items = Array.isArray(value) ? (value as Values[]) : [];
  const max = field.max_items ?? 12;
  const subfields = field.fields ?? [];
  return (
    <div className="grid gap-2">
      {items.map((item, i) => (
        <details key={i} className="rounded-md border border-border p-2" open={items.length <= 2}>
          <summary className="flex cursor-pointer items-center justify-between text-sm font-medium">
            <span>
              {String(item.label ?? item.title ?? item.heading ?? item.author ?? item.name ?? `Item ${i + 1}`) || `Item ${i + 1}`}
            </span>
            <span className="flex gap-1" onClick={(e) => e.preventDefault()}>
              <Button type="button" size="sm" variant="ghost" aria-label="Move up" disabled={i === 0} onClick={() => onChange(moveItem(items, i, i - 1))}>
                ↑
              </Button>
              <Button type="button" size="sm" variant="ghost" aria-label="Move down" disabled={i === items.length - 1} onClick={() => onChange(moveItem(items, i, i + 1))}>
                ↓
              </Button>
              <Button type="button" size="sm" variant="ghost" aria-label="Remove item" onClick={() => onChange(items.filter((_, j) => j !== i))}>
                ✕
              </Button>
            </span>
          </summary>
          <div className="mt-2">
            <SettingsForm
              fields={subfields}
              values={item}
              idPrefix={`${field.name}-${i}`}
              onChange={(next) => onChange(items.map((it, j) => (j === i ? next : it)))}
            />
          </div>
        </details>
      ))}
      <Button type="button" size="sm" variant="outline" disabled={items.length >= max} onClick={() => onChange([...items, defaultsFor(subfields)])}>
        Add {field.label.toLowerCase().replace(/s$/, "")}
      </Button>
    </div>
  );
}

/** Generic form generated from the server-provided field schema. */
export function SettingsForm({
  fields,
  values,
  onChange,
  idPrefix,
}: {
  fields: FieldDef[];
  values: Values;
  onChange: (next: Values) => void;
  idPrefix: string;
}) {
  return (
    <div className="grid gap-3">
      {fields.map((f) => {
        const id = `${idPrefix}-${f.name}`;
        const control = (
          <FieldControl field={f} id={id} value={values[f.name]} onChange={(v) => onChange({ ...values, [f.name]: v })} />
        );
        if (f.kind === "boolean") return <div key={f.name}>{control}</div>;
        return (
          <div key={f.name} className="grid gap-1.5">
            <label htmlFor={id} className="text-xs font-medium text-muted-foreground">
              {f.label}
            </label>
            {control}
            {f.help ? <p className="text-xs text-muted-foreground">{f.help}</p> : null}
          </div>
        );
      })}
    </div>
  );
}
