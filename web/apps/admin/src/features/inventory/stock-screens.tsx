"use client";

import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import { adminApi, errorText, useInventoryMutation, useLocations, useStock, useStockDetail } from "./api";
import { InventoryNav, VariantPicker, can } from "./shared";

export function StockScreen() {
  const router = useRouter();
  const locations = useLocations();
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [location, setLocation] = useState("");
  const [low, setLow] = useState(false);
  const [page, setPage] = useState(1);
  const stock = useStock({ q: search || undefined, location: location || undefined, low: low || undefined, page });
  const rows = stock.data?.results ?? [];
  const pages = Math.max(1, Math.ceil((stock.data?.count ?? 0) / 25));
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <PageHeader title="Stock" description="Stock across your locations. Available = on hand minus what is reserved for orders." />
      {locations.data && locations.data.length === 0 ? (
        <Alert>Add a location first. <Link className="underline" href="/inventory/locations">Locations</Link></Alert>
      ) : null}
      <div className="flex flex-wrap items-end gap-2">
        <form role="search" className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setSearch(q.trim()); setPage(1); }}>
          <Input aria-label="Search stock" placeholder="Product, SKU or barcode" className="w-64" value={q} onChange={(e) => setQ(e.target.value)} />
          <Button type="submit" variant="outline">Search</Button>
        </form>
        <Select aria-label="Location" className="w-52" value={location} onChange={(e) => { setLocation(e.target.value); setPage(1); }}>
          <option value="">All locations</option>
          {(locations.data ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
        </Select>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={low} onChange={(e) => { setLow(e.target.checked); setPage(1); }} /> Low stock only</label>
        <div className="ml-auto w-72"><VariantPicker label="Scan to open" onPick={(v) => router.push(`/inventory/stock/${v.id}`)} /></div>
      </div>
      {stock.isError ? <Alert variant="destructive">{stock.error.message}</Alert> : null}
      {stock.data && rows.length === 0 ? <EmptyState>No products that track inventory match.</EmptyState> : null}
      {rows.length ? (
        <Table>
          <THead><tr><TH>Product</TH><TH>SKU</TH><TH className="text-right">On hand</TH><TH className="text-right">Reserved</TH><TH className="text-right">Available</TH><TH className="text-right">Damaged</TH><TH className="text-right">Value</TH></tr></THead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.variant.id}>
                <TD>
                  <Link className="font-medium hover:underline" href={`/inventory/stock/${r.variant.id}`}>{r.variant.label}</Link>
                  {r.low ? <Badge tone="warning" className="ml-2">low</Badge> : null}
                </TD>
                <TD><code className="text-xs">{r.variant.sku}</code></TD>
                <TD className="text-right">{r.on_hand}</TD>
                <TD className="text-right">{r.reserved}</TD>
                <TD className="text-right font-medium">{r.available}</TD>
                <TD className="text-right">{r.damaged}</TD>
                <TD className="text-right">{r.value}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
      {pages > 1 ? (
        <nav aria-label="Pagination" className="flex items-center gap-2 text-sm">
          <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
          <span>Page {page} of {pages}</span>
          <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</Button>
        </nav>
      ) : null}
    </div>
  );
}

const REASONS = [
  { value: "found", label: "Found / added" },
  { value: "correction", label: "Correction" },
  { value: "loss", label: "Loss" },
  { value: "theft", label: "Theft" },
  { value: "return", label: "Customer return" },
  { value: "other", label: "Other" },
];

export function StockCardScreen({ variantId }: { variantId: string }) {
  const { me } = useSession();
  const detail = useStockDetail(variantId);
  const locations = useLocations();
  if (detail.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (detail.isError) return <Alert variant="destructive">{detail.error.message}</Alert>;
  const d = detail.data;
  const sum = (k: "on_hand" | "reserved" | "damaged") => d.levels.reduce((n, l) => n + l[k], 0);
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <div>
        <Link href="/inventory" className="text-sm text-muted-foreground underline">← Stock</Link>
        <PageHeader title={d.variant.label} description={<>SKU <code>{d.variant.sku}</code>{d.variant.barcode ? <> · barcode <code>{d.variant.barcode}</code></> : null} · average cost {d.average_cost}</>} />
      </div>
      <div className="grid gap-4 sm:grid-cols-4">
        {([["On hand", sum("on_hand")], ["Reserved", sum("reserved")], ["Available", sum("on_hand") - sum("reserved")], ["Damaged", sum("damaged")]] as const).map(([label, n]) => (
          <Card key={label}><CardContent className="pt-6"><p className="text-xs text-muted-foreground">{label}</p><p className="text-2xl font-semibold" aria-label={label}>{n}</p></CardContent></Card>
        ))}
      </div>
      <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader><CardTitle className="text-base">By location</CardTitle></CardHeader>
            <CardContent>
              {d.levels.length === 0 ? <p className="text-sm text-muted-foreground">No stock yet.</p> : (
                <Table aria-label="Stock by location">
                  <THead><tr><TH>Location</TH><TH>Batch</TH><TH className="text-right">On hand</TH><TH className="text-right">Reserved</TH><TH className="text-right">Damaged</TH></tr></THead>
                  <tbody>
                    {d.levels.map((l) => (
                      <tr key={`${l.location}-${l.batch?.id ?? ""}`}>
                        <TD>{l.location_name}</TD>
                        <TD>{l.batch ? <>{l.batch.number}{l.batch.expires_on ? <span className="text-xs text-muted-foreground"> · exp {l.batch.expires_on}</span> : null}</> : "—"}</TD>
                        <TD className="text-right">{l.on_hand}</TD><TD className="text-right">{l.reserved}</TD><TD className="text-right">{l.damaged}</TD>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-base">Recent movements</CardTitle></CardHeader>
            <CardContent>
              <Table aria-label="Recent movements">
                <THead><tr><TH>When</TH><TH>Type</TH><TH>Location</TH><TH className="text-right">Change</TH><TH className="text-right">After</TH><TH>Reference</TH></tr></THead>
                <tbody>
                  {d.movements.map((m) => (
                    <tr key={m.id}>
                      <TD className="whitespace-nowrap text-xs">{formatDateTime(m.created_at)}</TD>
                      <TD>{m.kind.replace("_", " ")}{m.reason ? <span className="text-xs text-muted-foreground"> · {m.reason}</span> : null}</TD>
                      <TD>{m.location_name}{m.batch_number ? ` · ${m.batch_number}` : ""}</TD>
                      <TD className="text-right">{(m.on_hand_change ?? 0) > 0 ? `+${m.on_hand_change}` : (m.on_hand_change ?? 0)}{m.reserved_change ? <span className="text-xs text-muted-foreground"> (res {(m.reserved_change ?? 0) > 0 ? "+" : ""}{m.reserved_change})</span> : null}</TD>
                      <TD className="text-right">{m.on_hand_after}</TD>
                      <TD className="text-xs">{m.reference}{m.note ? ` ${m.note}` : ""}</TD>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </CardContent>
          </Card>
        </div>
        <div className="grid content-start gap-6">
          {can(me.permissions, "inventory.adjustment.create") ? (
            <StockOperation variantId={variantId} trackBatches={d.track_batches} locations={locations.data ?? []}
              batches={d.batches.map((b) => ({ id: b.id, number: b.number }))} />
          ) : null}
          {can(me.permissions, "inventory.stock.manage_settings") ? (
            <VariantSettings key={JSON.stringify(d.reorder_rules) + d.track_batches} variantId={variantId} trackBatches={d.track_batches}
              rules={d.reorder_rules} locations={locations.data ?? []} />
          ) : null}
        </div>
      </div>
    </div>
  );
}

function StockOperation({ variantId, trackBatches, locations, batches }: {
  variantId: string; trackBatches: boolean; locations: adminApi.Location[]; batches: { id: string; number: string }[];
}) {
  const [op, setOp] = useState<"adjust" | "damage" | "write_off">("adjust");
  const [location, setLocation] = useState("");
  const [quantity, setQuantity] = useState("");
  const [reason, setReason] = useState("found");
  const [note, setNote] = useState("");
  const [batch, setBatch] = useState("");
  const [batchNumber, setBatchNumber] = useState("");
  const [expires, setExpires] = useState("");
  const loc = location || locations.find((l) => l.is_default)?.id || "";
  const mut = useInventoryMutation(async (body: adminApi.StockOperationRequest) => {
    if (op === "adjust") return (await adminApi.inventoryStockAdjustCreate(body)).data;
    if (op === "damage") return (await adminApi.inventoryStockDamageCreate(body)).data;
    return (await adminApi.inventoryStockWriteOffCreate(body)).data;
  });
  const n = Number(quantity);
  const adding = op === "adjust" && n > 0;
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Change stock</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          const body: adminApi.StockOperationRequest = {
            variant: variantId, location: loc, note,
            ...(op === "adjust" ? { quantity_change: n, reason } : { quantity: n }),
            ...(trackBatches ? (adding && batchNumber ? { batch_number: batchNumber, expires_on: expires || null } : { batch: batch || null }) : {}),
          };
          await mut.mutateAsync(body).then(() => { setQuantity(""); setNote(""); setBatchNumber(""); setExpires(""); }, () => undefined);
        }}>
          {mut.error ? <Alert variant="destructive">{errorText(mut.error)}</Alert> : null}
          {mut.isSuccess ? <Alert variant="success">Stock updated.</Alert> : null}
          <Field label="Action" htmlFor="op-kind">
            <Select id="op-kind" value={op} onChange={(e) => setOp(e.target.value as typeof op)}>
              <option value="adjust">Adjust (add or remove)</option>
              <option value="damage">Mark as damaged</option>
              <option value="write_off">Write off damaged</option>
            </Select>
          </Field>
          <Field label="Location" htmlFor="op-location">
            <Select id="op-location" value={loc} onChange={(e) => setLocation(e.target.value)}>
              {locations.filter((l) => l.is_active).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </Select>
          </Field>
          <FormField label={op === "adjust" ? "Quantity change (+/-)" : "Quantity"} name="op-quantity" inputMode="numeric" value={quantity} onChange={(e) => setQuantity(e.target.value)} />
          {op === "adjust" ? (
            <Field label="Reason" htmlFor="op-reason">
              <Select id="op-reason" value={reason} onChange={(e) => setReason(e.target.value)}>{REASONS.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}</Select>
            </Field>
          ) : null}
          {trackBatches ? (
            adding ? (
              <div className="grid grid-cols-2 gap-2">
                <FormField label="Batch number" name="op-batch-number" value={batchNumber} onChange={(e) => setBatchNumber(e.target.value)} />
                <FormField label="Expires on" name="op-expires" type="date" value={expires} onChange={(e) => setExpires(e.target.value)} />
              </div>
            ) : (
              <Field label="Batch" htmlFor="op-batch">
                <Select id="op-batch" value={batch} onChange={(e) => setBatch(e.target.value)}>
                  <option value="">Choose a batch</option>
                  {batches.map((b) => <option key={b.id} value={b.id}>{b.number}</option>)}
                </Select>
              </Field>
            )
          ) : null}
          <FormField label="Note" name="op-note" value={note} onChange={(e) => setNote(e.target.value)} />
          <Button type="submit" disabled={mut.isPending || !quantity || !loc}>Save</Button>
        </form>
      </CardContent>
    </Card>
  );
}

function VariantSettings({ variantId, trackBatches, rules, locations }: {
  variantId: string; trackBatches: boolean; rules: readonly adminApi.ReorderRule[]; locations: adminApi.Location[];
}) {
  const [batches, setBatches] = useState(trackBatches);
  const [draft, setDraft] = useState(rules.map((r) => ({ ...r })));
  const mut = useInventoryMutation(async (body: adminApi.PatchedVariantConfigRequest) => (await adminApi.inventoryStockSettingsPartialUpdate(variantId, body)).data);
  const free = locations.filter((l) => !draft.some((r) => r.location === l.id));
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Stock settings</CardTitle></CardHeader>
      <CardContent className="grid gap-3">
        {mut.error ? <Alert variant="destructive">{errorText(mut.error)}</Alert> : null}
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={batches} onChange={(e) => setBatches(e.target.checked)} /> Track batches and expiry
        </label>
        <p className="text-xs text-muted-foreground">Can only change before the product has any stock.</p>
        <span className="text-sm font-medium">Reorder points</span>
        {draft.map((r, i) => (
          <div key={r.location} className="flex items-center gap-2 text-sm">
            <span className="flex-1">{locations.find((l) => l.id === r.location)?.name}</span>
            <Input aria-label="Reorder point" type="number" min={0} className="w-20" value={r.reorder_point} onChange={(e) => setDraft((d) => d.map((x, j) => (j === i ? { ...x, reorder_point: Number(e.target.value) } : x)))} />
            <Input aria-label="Reorder quantity" type="number" min={0} className="w-20" value={r.reorder_quantity} onChange={(e) => setDraft((d) => d.map((x, j) => (j === i ? { ...x, reorder_quantity: Number(e.target.value) } : x)))} />
            <Button type="button" size="sm" variant="ghost" aria-label="Remove rule" onClick={() => setDraft((d) => d.filter((_, j) => j !== i))}>✕</Button>
          </div>
        ))}
        {free.length ? (
          <Select aria-label="Add reorder point for" value="" onChange={(e) => e.target.value && setDraft((d) => [...d, { location: e.target.value, reorder_point: 5, reorder_quantity: 20 }])}>
            <option value="">+ Reorder point for…</option>
            {free.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </Select>
        ) : null}
        <Button type="button" variant="outline" disabled={mut.isPending}
          onClick={() => mut.mutate({ ...(batches !== trackBatches ? { track_batches: batches } : {}), reorder_rules: draft })}>
          Save settings
        </Button>
      </CardContent>
    </Card>
  );
}
