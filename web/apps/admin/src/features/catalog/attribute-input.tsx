"use client";

import { Button, Input, Select } from "@platform/ui";
import { useRef, useState } from "react";

import { MediaLibrary } from "@/features/builder/media-picker";

import { errorText, useCatalogMutations } from "./api";
import type { Attribute } from "./model";

type Option = { value: string; label: string; swatch: string };
const optionsOf = (a: Attribute) => (a.options ?? []) as unknown as Option[];

/** Editable control for one attribute value, chosen by the attribute's type. */
export function AttributeInput({
  attr,
  id,
  value,
  onChange,
  invalid,
}: {
  attr: Attribute;
  id: string;
  value: unknown;
  onChange: (v: unknown) => void;
  invalid?: boolean;
}) {
  const aria = { "aria-invalid": invalid ? true : undefined } as const;
  switch (attr.type) {
    case "number":
      return <Input id={id} inputMode="decimal" value={value === undefined || value === null ? "" : String(value)} onChange={(e) => onChange(e.target.value)} {...aria} />;
    case "dropdown":
      return (
        <Select id={id} value={typeof value === "string" ? value : ""} onChange={(e) => onChange(e.target.value || undefined)} {...aria}>
          <option value="">—</option>
          {optionsOf(attr).map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </Select>
      );
    case "multi_select": {
      const set = new Set(Array.isArray(value) ? (value as string[]) : []);
      return (
        <fieldset id={id} className="flex flex-wrap gap-3" aria-label={attr.name}>
          {optionsOf(attr).map((o) => (
            <label key={o.value} className="flex items-center gap-1.5 text-sm">
              <input
                type="checkbox"
                checked={set.has(o.value)}
                onChange={(e) => {
                  const next = new Set(set);
                  if (e.target.checked) next.add(o.value);
                  else next.delete(o.value);
                  onChange(optionsOf(attr).map((x) => x.value).filter((v) => next.has(v)));
                }}
              />
              {o.label}
            </label>
          ))}
        </fieldset>
      );
    }
    case "boolean":
      return (
        <Select id={id} value={value === true ? "true" : value === false ? "false" : ""} onChange={(e) => onChange(e.target.value === "" ? undefined : e.target.value === "true")} {...aria}>
          <option value="">—</option>
          <option value="true">Yes</option>
          <option value="false">No</option>
        </Select>
      );
    case "date":
      return <Input id={id} type="date" value={typeof value === "string" ? value : ""} onChange={(e) => onChange(e.target.value || undefined)} {...aria} />;
    case "color": {
      const v = typeof value === "string" ? value : "";
      return (
        <div className="flex gap-2">
          <input type="color" aria-label={`${attr.name} picker`} value={/^#[0-9a-f]{6}$/i.test(v) ? v : "#000000"} onChange={(e) => onChange(e.target.value)} className="h-10 w-12 rounded border border-input" />
          <Input id={id} value={v} placeholder="#1a2b3c" onChange={(e) => onChange(e.target.value || undefined)} {...aria} />
        </div>
      );
    }
    case "measurement": {
      const v = (value ?? {}) as { value?: unknown; unit?: string };
      const units = (attr.units as string[] | undefined) ?? [];
      return (
        <div className="flex gap-2">
          <Input id={id} inputMode="decimal" value={v.value === undefined ? "" : String(v.value)}
            onChange={(e) => onChange(e.target.value === "" ? undefined : { value: e.target.value, unit: v.unit ?? units[0] ?? "" })} {...aria} />
          <Select aria-label={`${attr.name} unit`} className="w-28" value={v.unit ?? units[0] ?? ""}
            onChange={(e) => onChange({ value: v.value ?? "", unit: e.target.value })}>
            {units.map((u) => <option key={u} value={u}>{u}</option>)}
          </Select>
        </div>
      );
    }
    case "range": {
      const v = (value ?? {}) as { min?: unknown; max?: unknown };
      const set = (k: "min" | "max", s: string) => {
        const next = { min: v.min ?? "", max: v.max ?? "", [k]: s };
        onChange(next.min === "" && next.max === "" ? undefined : next);
      };
      return (
        <div className="flex items-center gap-2">
          <Input id={id} aria-label={`${attr.name} minimum`} inputMode="decimal" value={v.min === undefined ? "" : String(v.min)} onChange={(e) => set("min", e.target.value)} {...aria} />
          <span aria-hidden>–</span>
          <Input aria-label={`${attr.name} maximum`} inputMode="decimal" value={v.max === undefined ? "" : String(v.max)} onChange={(e) => set("max", e.target.value)} />
        </div>
      );
    }
    case "image":
      return <ImageAssetInput id={id} label={attr.name} value={typeof value === "string" ? value : ""} onChange={onChange} />;
    case "file":
      return <DocumentInput id={id} label={attr.name} value={typeof value === "string" ? value : ""} onChange={onChange} />;
    default:
      return <Input id={id} value={typeof value === "string" ? value : ""} onChange={(e) => onChange(e.target.value)} {...aria} />;
  }
}

function ImageAssetInput({ id, label, value, onChange }: { id: string; label: string; value: string; onChange: (v: unknown) => void }) {
  const [open, setOpen] = useState(false);
  const [url, setUrl] = useState<string | null>(null);
  return (
    <div className="flex items-center gap-3">
      {value && url ? (
        // eslint-disable-next-line @next/next/no-img-element -- tenant media
        <img src={url} alt="" className="h-12 w-12 rounded border border-border object-cover" />
      ) : (
        <span className="text-xs text-muted-foreground">{value ? "Image selected" : "No image"}</span>
      )}
      <Button id={id} type="button" size="sm" variant="outline" aria-label={`${label}: choose image`} onClick={() => setOpen(true)}>
        {value ? "Change" : "Choose image"}
      </Button>
      {value ? <Button type="button" size="sm" variant="ghost" onClick={() => onChange(undefined)}>Remove</Button> : null}
      {open ? (
        <MediaLibrary onClose={() => setOpen(false)} onPick={(m) => { setUrl(m.url); onChange(m.id); setOpen(false); }} />
      ) : null}
    </div>
  );
}

function DocumentInput({ id, label, value, onChange }: { id: string; label: string; value: string; onChange: (v: unknown) => void }) {
  const { uploadDocument } = useCatalogMutations();
  const input = useRef<HTMLInputElement>(null);
  const [name, setName] = useState<string | null>(null);
  return (
    <div className="grid gap-1">
      <div className="flex items-center gap-3">
        <span className="text-xs text-muted-foreground">{value ? (name ?? "PDF attached") : "No document"}</span>
        <input ref={input} type="file" accept="application/pdf" className="hidden" aria-label={`${label}: upload PDF`}
          onChange={async (e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (!file) return;
            await uploadDocument.mutateAsync(file).then((d) => { setName(d.name); onChange(d.id); }, () => undefined);
          }} />
        <Button id={id} type="button" size="sm" variant="outline" disabled={uploadDocument.isPending} onClick={() => input.current?.click()}>
          {uploadDocument.isPending ? "Uploading…" : value ? "Replace PDF" : "Upload PDF"}
        </Button>
        {value ? <Button type="button" size="sm" variant="ghost" onClick={() => onChange(undefined)}>Remove</Button> : null}
      </div>
      {uploadDocument.error ? <p className="text-xs text-destructive">{errorText(uploadDocument.error)}</p> : null}
    </div>
  );
}
