"use client";

import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { useCategories } from "@/features/catalog/api";
import { formatDateTime } from "@/lib/format";

import { type VariantRef, adminApi, errorText, useInventoryMutation, useLocations } from "./api";
import { InventoryNav, VariantPicker, can } from "./shared";

const P = "/api/v1/admin/inventory";
const TONE = { draft: "neutral", in_progress: "info", review: "warning", applied: "success", cancelled: "neutral" } as const;

export function CountSheetsScreen() {
  const { me } = useSession();
  const router = useRouter();
  const sheets = useQuery({ queryKey: [P, "count-sheets"], queryFn: async ({ signal }) => (await adminApi.inventoryCountSheetsList({}, { signal })).data });
  const locations = useLocations();
  const categories = useCategories();
  const [location, setLocation] = useState("");
  const [scope, setScope] = useState<"all" | "category" | "items">("all");
  const [category, setCategory] = useState("");
  const [items, setItems] = useState<VariantRef[]>([]);
  const [freeze, setFreeze] = useState(true);
  const [blind, setBlind] = useState(false);
  const [note, setNote] = useState("");
  const loc = location || (locations.data ?? []).find((l) => l.is_default)?.id || "";
  const create = useInventoryMutation(async () =>
    (await adminApi.inventoryCountSheetsCreate({
      location: loc, freeze, blind, note,
      ...(scope === "category" && category ? { category } : {}),
      ...(scope === "items" ? { variants: items.map((v) => v.id) } : {}),
    })).data);
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <PageHeader title="Count sheets" description="Plan a stock count: freeze the items, count (blind if you like), review the differences, then apply them." />
      {can(me.permissions, "inventory.count.create") ? (
        <Card>
          <CardHeader><CardTitle className="text-base">New count sheet</CardTitle></CardHeader>
          <CardContent>
            <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); create.mutate(undefined, { onSuccess: (s) => router.push(`/inventory/count-sheets/${s.id}`) }); }}>
              {create.error ? <Alert variant="destructive">{errorText(create.error)}</Alert> : null}
              <div className="grid gap-4 md:grid-cols-3">
                <Field label="Location" htmlFor="sheet-location">
                  <Select id="sheet-location" value={loc} onChange={(e) => setLocation(e.target.value)}>{(locations.data ?? []).filter((l) => l.is_active).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</Select>
                </Field>
                <Field label="What to count" htmlFor="sheet-scope">
                  <Select id="sheet-scope" value={scope} onChange={(e) => setScope(e.target.value as typeof scope)}>
                    <option value="all">Everything at this location</option>
                    <option value="category">A category</option>
                    <option value="items">Chosen items</option>
                  </Select>
                </Field>
                <FormField label="Note" name="sheet-note" value={note} onChange={(e) => setNote(e.target.value)} />
              </div>
              {scope === "category" ? (
                <Field label="Category" htmlFor="sheet-category">
                  <Select id="sheet-category" value={category} onChange={(e) => setCategory(e.target.value)} required>
                    <option value="">Choose…</option>
                    {(categories.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </Select>
                </Field>
              ) : null}
              {scope === "items" ? (
                <div className="grid gap-2 text-sm">
                  {items.map((v) => (
                    <div key={v.id} className="flex items-center gap-2">
                      <span className="flex-1">{v.label} <code className="text-xs">{v.sku}</code></span>
                      <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${v.sku}`} onClick={() => setItems(items.filter((x) => x.id !== v.id))}>✕</Button>
                    </div>
                  ))}
                  <VariantPicker onPick={(v) => { if (!items.some((x) => x.id === v.id)) setItems([...items, v]); }} />
                </div>
              ) : null}
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={freeze} onChange={(e) => setFreeze(e.target.checked)} />
                Freeze these items while counting (no adjustments, transfers or receipts; sales continue)
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={blind} onChange={(e) => setBlind(e.target.checked)} />
                Blind count (counters do not see the expected quantities)
              </label>
              <div><Button type="submit" disabled={create.isPending || !loc || (scope === "items" && !items.length) || (scope === "category" && !category)}>Create count sheet</Button></div>
            </form>
          </CardContent>
        </Card>
      ) : null}
      {sheets.data && sheets.data.results.length === 0 ? <EmptyState>No count sheets yet.</EmptyState> : null}
      {sheets.data?.results.length ? (
        <Table aria-label="Count sheets">
          <THead><tr><TH>Number</TH><TH>Location</TH><TH>Status</TH><TH className="text-right">Counted</TH><TH>Created</TH></tr></THead>
          <tbody>
            {sheets.data.results.map((s) => (
              <tr key={s.id}>
                <TD className="font-medium"><Link className="underline" href={`/inventory/count-sheets/${s.id}`}>{s.number}</Link>{s.freeze ? " · frozen" : ""}{s.blind ? " · blind" : ""}</TD>
                <TD>{s.location_name}{s.category_name ? ` · ${s.category_name}` : ""}</TD>
                <TD><Badge tone={TONE[s.status as keyof typeof TONE] ?? "neutral"}>{s.status_label}</Badge></TD>
                <TD className="text-right">{s.counted_count} / {s.line_count}</TD>
                <TD className="text-xs">{formatDateTime(s.created_at)}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </div>
  );
}

export function CountSheetScreen({ id }: { id: string }) {
  const { me } = useSession();
  const sheet = useQuery({ queryKey: [P, "count-sheets", id], queryFn: async ({ signal }) => (await adminApi.inventoryCountSheetsRetrieve(id, { signal })).data });
  const [entries, setEntries] = useState<Record<string, string>>({});
  const [code, setCode] = useState("");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const act = useInventoryMutation(async (v: { action: "start" | "save" | "scan" | "submit" | "recount" | "apply" | "cancel" }) => {
    if (v.action === "start") return (await adminApi.inventoryCountSheetsStartCreate(id)).data;
    if (v.action === "save") {
      const lines = Object.entries(entries).filter(([, q]) => q !== "").map(([line, q]) => ({ line, counted: Number(q) }));
      return (await adminApi.inventoryCountSheetsCountsCreate(id, { lines })).data;
    }
    if (v.action === "scan") return (await adminApi.inventoryCountSheetsScanCreate(id, { code })).data;
    if (v.action === "submit") return (await adminApi.inventoryCountSheetsSubmitCreate(id)).data;
    if (v.action === "recount") return (await adminApi.inventoryCountSheetsRecountCreate(id, { lines: [...picked] })).data;
    if (v.action === "apply") return (await adminApi.inventoryCountSheetsApplyCreate(id)).data;
    return (await adminApi.inventoryCountSheetsCancelCreate(id)).data;
  });
  const run = (action: Parameters<typeof act.mutate>[0]["action"]) =>
    act.mutate({ action }, {
      onSuccess: () => {
        if (action === "save") setEntries({});
        if (action === "scan") setCode("");
        if (action === "recount") setPicked(new Set());
      },
    });
  if (sheet.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (sheet.isError) return <Alert variant="destructive">{errorText(sheet.error)}</Alert>;
  const s = act.data && act.data.id === id ? act.data : sheet.data;
  const edit = can(me.permissions, "inventory.count.create");
  const counting = s.status === "in_progress";
  const review = s.status === "review" || s.status === "applied";
  const totalUnits = s.lines.reduce((a, l) => a + (l.difference ?? 0), 0);
  const totalValue = s.lines.reduce((a, l) => a + Number(l.value ?? 0), 0);
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <div>
        <Link href="/inventory/count-sheets" className="text-sm text-muted-foreground underline">← Count sheets</Link>
        <PageHeader
          title={`Count ${s.number}`}
          description={<>{s.location_name}{s.category_name ? ` · ${s.category_name}` : ""} · <Badge tone={TONE[s.status as keyof typeof TONE] ?? "neutral"}>{s.status_label}</Badge>{s.freeze ? " · items frozen while open" : ""}{s.blind ? " · blind count" : ""}{s.applied_count ? ` · applied as ${s.applied_count}` : ""}</>}
        />
      </div>
      {act.error ? <Alert variant="destructive">{errorText(act.error)}</Alert> : null}
      {edit ? (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Count actions">
          {s.status === "draft" ? <Button onClick={() => run("start")} disabled={act.isPending}>Start counting</Button> : null}
          {counting ? <Button onClick={() => run("submit")} disabled={act.isPending}>Finish and review</Button> : null}
          {s.status === "review" ? <Button onClick={() => { if (window.confirm("Apply these differences to stock?")) run("apply"); }} disabled={act.isPending}>Apply to stock</Button> : null}
          {s.status === "review" ? <Button variant="outline" onClick={() => run("recount")} disabled={act.isPending || !picked.size}>Recount selected</Button> : null}
          {["draft", "in_progress", "review"].includes(s.status) ? <Button variant="ghost" onClick={() => { if (window.confirm("Cancel this count?")) run("cancel"); }} disabled={act.isPending}>Cancel count</Button> : null}
        </div>
      ) : null}
      {counting && edit ? (
        <Card>
          <CardHeader><CardTitle className="text-base">Scan</CardTitle></CardHeader>
          <CardContent>
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (code.trim()) run("scan"); }}>
              <Input aria-label="Scan barcode or SKU" placeholder="Scan barcode or SKU (adds 1)" value={code} onChange={(e) => setCode(e.target.value)} autoFocus />
              <Button type="submit" variant="outline" disabled={act.isPending}>Add 1</Button>
            </form>
          </CardContent>
        </Card>
      ) : null}
      <Table aria-label="Count lines">
        <THead>
          <tr>
            {s.status === "review" ? <TH><span className="sr-only">Select</span></TH> : null}
            <TH>Item</TH>
            {!s.blind || review ? <TH className="text-right">Expected</TH> : null}
            <TH className="text-right">Counted</TH>
            {review ? <><TH className="text-right">Difference</TH><TH className="text-right">Value</TH></> : null}
          </tr>
        </THead>
        <tbody>
          {s.lines.map((l) => (
            <tr key={l.id}>
              {s.status === "review" ? (
                <TD><input type="checkbox" aria-label={`Recount ${l.variant.sku}`} checked={picked.has(l.id)} onChange={(e) => setPicked((p) => { const n = new Set(p); if (e.target.checked) n.add(l.id); else n.delete(l.id); return n; })} /></TD>
              ) : null}
              <TD>{l.variant.label} <code className="text-xs">{l.variant.sku}</code>{l.batch_number ? <span className="text-xs"> · batch {l.batch_number}</span> : null}{l.recount ? <Badge tone="warning">recount</Badge> : null}</TD>
              {!s.blind || review ? (
                <TD className="text-right">
                  {l.expected ?? l.start_on_hand ?? "—"}
                  {review && l.start_on_hand !== null && l.expected !== null && l.start_on_hand !== l.expected ? <span className="block text-xs text-muted-foreground">{l.start_on_hand} at start; sales during the count included</span> : null}
                </TD>
              ) : null}
              <TD className="text-right">
                {counting && edit ? (
                  <Input aria-label={`Counted ${l.variant.sku}`} type="number" min={0} className="ml-auto w-24" placeholder={l.counted === null ? "" : String(l.counted)}
                    value={entries[l.id] ?? (l.counted === null ? "" : String(l.counted))} onChange={(e) => setEntries((x) => ({ ...x, [l.id]: e.target.value }))} />
                ) : (l.counted ?? "—")}
              </TD>
              {review ? (
                <>
                  <TD className={`text-right ${l.difference ? "font-medium" : ""}`}>{l.difference === null ? "—" : l.difference > 0 ? `+${l.difference}` : l.difference}</TD>
                  <TD className="text-right">{l.value ?? "—"}</TD>
                </>
              ) : null}
            </tr>
          ))}
        </tbody>
      </Table>
      {counting && edit ? <div><Button onClick={() => run("save")} disabled={act.isPending || !Object.values(entries).some((q) => q !== "")}>Save counts</Button></div> : null}
      {review ? <p className="text-sm" data-testid="variance-total">Total difference: {totalUnits > 0 ? `+${totalUnits}` : totalUnits} units, value {totalValue.toFixed(2)}</p> : null}
    </div>
  );
}
