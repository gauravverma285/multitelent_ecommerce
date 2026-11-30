"use client";

import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import Link from "next/link";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import { adminApi, errorText, useInventoryMutation, useLocations, useLowStock, useMovements, useStockSettings, useValuation } from "./api";
import { InventoryNav, can } from "./shared";

export function LocationsScreen() {
  const { me } = useSession();
  const locations = useLocations();
  const [editing, setEditing] = useState<adminApi.Location | "new" | null>(null);
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <PageHeader title="Locations" description="Warehouses and stores that hold stock. Online orders are fulfilled from locations marked for online orders."
        actions={can(me.permissions, "inventory.location.create") ? <Button onClick={() => setEditing("new")}>New location</Button> : null} />
      {editing ? <LocationForm key={editing === "new" ? "new" : editing.id} location={editing === "new" ? null : editing} onDone={() => setEditing(null)} /> : null}
      {locations.data && locations.data.length === 0 ? <EmptyState>No locations yet.</EmptyState> : null}
      {locations.data?.length ? (
        <Table>
          <THead><tr><TH>Name</TH><TH>Code</TH><TH>Type</TH><TH>City</TH><TH>Status</TH><TH><span className="sr-only">Actions</span></TH></tr></THead>
          <tbody>
            {locations.data.map((l) => (
              <tr key={l.id}>
                <TD className="font-medium">{l.name} {l.is_default ? <Badge tone="info">default</Badge> : null}</TD>
                <TD><code className="text-xs">{l.code}</code></TD>
                <TD>{l.type}</TD>
                <TD>{l.city || "—"}</TD>
                <TD className="flex flex-wrap gap-1">
                  {l.is_active ? <Badge tone="success">active</Badge> : <Badge>inactive</Badge>}
                  {l.fulfils_online ? <Badge>online orders</Badge> : null}
                </TD>
                <TD className="text-right">{can(me.permissions, "inventory.location.edit") ? <Button size="sm" variant="outline" aria-label={`Edit ${l.name}`} onClick={() => setEditing(l)}>Edit</Button> : null}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
      {can(me.permissions, "inventory.stock.manage_settings") ? <StockSettingsCard /> : null}
    </div>
  );
}

function LocationForm({ location, onDone }: { location: adminApi.Location | null; onDone: () => void }) {
  const [v, setV] = useState({
    name: location?.name ?? "", code: location?.code ?? "", type: location?.type ?? "warehouse",
    address_line1: location?.address_line1 ?? "", city: location?.city ?? "", state: location?.state ?? "",
    postal_code: location?.postal_code ?? "", country: location?.country ?? "", phone: location?.phone ?? "",
    is_active: location?.is_active ?? true, fulfils_online: location?.fulfils_online ?? true, is_default: location?.is_default ?? false,
  });
  const mut = useInventoryMutation(async (body: adminApi.LocationWriteRequest) =>
    location ? (await adminApi.inventoryLocationsPartialUpdate(location.id, body)).data : (await adminApi.inventoryLocationsCreate(body)).data);
  const del = useInventoryMutation(async (id: string) => { await adminApi.inventoryLocationsDestroy(id); });
  const text = (k: keyof typeof v, label: string) => (
    <FormField label={label} name={`loc-${k}`} value={String(v[k])} onChange={(e) => setV((s) => ({ ...s, [k]: e.target.value }))} />
  );
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">{location ? `Edit ${location.name}` : "New location"}</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={async (e) => { e.preventDefault(); await mut.mutateAsync(v as adminApi.LocationWriteRequest).then(onDone, () => undefined); }}>
          {mut.error ?? del.error ? <Alert variant="destructive">{errorText(mut.error ?? del.error)}</Alert> : null}
          <div className="grid gap-4 md:grid-cols-3">
            {text("name", "Name")}{text("code", "Code")}
            <Field label="Type" htmlFor="loc-type">
              <Select id="loc-type" value={v.type} onChange={(e) => setV((s) => ({ ...s, type: e.target.value as typeof v.type }))}>
                <option value="warehouse">Warehouse</option><option value="store">Store</option>
              </Select>
            </Field>
            {text("address_line1", "Address")}{text("city", "City")}{text("state", "State")}
            {text("postal_code", "Postal code")}{text("country", "Country (2 letters)")}{text("phone", "Phone")}
          </div>
          <div className="flex flex-wrap gap-4 text-sm">
            {([["is_active", "Active"], ["fulfils_online", "Fulfils online orders"], ["is_default", "Default location"]] as const).map(([k, label]) => (
              <label key={k} className="flex items-center gap-2"><input type="checkbox" checked={v[k]} onChange={(e) => setV((s) => ({ ...s, [k]: e.target.checked }))} /> {label}</label>
            ))}
          </div>
          <div className="flex gap-2">
            <Button type="submit" disabled={mut.isPending || !v.name}>Save location</Button>
            <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
            {location ? <Button type="button" variant="outline" className="ml-auto" onClick={() => { if (window.confirm(`Delete ${location.name}?`)) void del.mutateAsync(location.id).then(onDone, () => undefined); }}>Delete</Button> : null}
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function StockSettingsCard() {
  const s = useStockSettings();
  if (!s.data) return null;
  return <StockSettingsForm key={JSON.stringify(s.data)} initial={s.data} />;
}

function StockSettingsForm({ initial }: { initial: adminApi.StockSettings }) {
  const [v, setV] = useState(initial);
  const mut = useInventoryMutation(async (body: adminApi.PatchedStockSettingsWriteRequest) => (await adminApi.inventorySettingsPartialUpdate(body)).data);
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Inventory settings</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-4 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); mut.mutate(v); }}>
          {mut.error ? <Alert variant="destructive" className="md:col-span-3">{errorText(mut.error)}</Alert> : null}
          {mut.isSuccess ? <Alert variant="success" className="md:col-span-3">Settings saved.</Alert> : null}
          <FormField label="Low stock at or below" name="set-threshold" type="number" min={0} value={v.low_stock_threshold ?? 0}
            onChange={(e) => setV((s) => ({ ...s, low_stock_threshold: Number(e.target.value) }))} />
          <FormField label="Hold stock during checkout (minutes)" name="set-minutes" type="number" min={1} max={1440} value={v.reservation_minutes ?? 15}
            onChange={(e) => setV((s) => ({ ...s, reservation_minutes: Number(e.target.value) }))} />
          <label className="flex items-center gap-2 self-end pb-2 text-sm">
            <input type="checkbox" checked={Boolean(v.show_quantities)} onChange={(e) => setV((s) => ({ ...s, show_quantities: e.target.checked }))} />
            Show exact quantities to shoppers
          </label>
          <div><Button type="submit" disabled={mut.isPending}>Save settings</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}

const KINDS = ["receipt", "adjustment", "count", "damage", "write_off", "transfer_out", "transfer_in", "reserve", "release", "sale", "return"];

export function ReportsScreen() {
  const { me } = useSession();
  const low = useLowStock();
  const valuation = useValuation();
  const locations = useLocations();
  const [kind, setKind] = useState("");
  const [location, setLocation] = useState("");
  const [page, setPage] = useState(1);
  const params = { kind: kind || undefined, location: location || undefined, page };
  const movements = useMovements(params);
  const exportHref = `/api/v1/admin/inventory/movements/export?${new URLSearchParams(Object.entries({ kind, location }).filter(([, x]) => x)).toString()}`;
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <PageHeader title="Reports" description="Low stock, inventory value at moving-average cost, and the full movement history." />
      <div className="grid gap-4 md:grid-cols-3">
        <Card><CardContent className="pt-6"><p className="text-xs text-muted-foreground">Inventory value</p><p className="text-2xl font-semibold" aria-label="Inventory value">{valuation.data?.total_value ?? "…"}</p></CardContent></Card>
        {(valuation.data?.locations ?? []).slice(0, 2).map((l) => (
          <Card key={l.location}><CardContent className="pt-6"><p className="text-xs text-muted-foreground">{l.name}</p><p className="text-2xl font-semibold">{l.value}</p></CardContent></Card>
        ))}
      </div>
      <Card>
        <CardHeader><CardTitle className="text-base">Low stock</CardTitle></CardHeader>
        <CardContent>
          {low.data && low.data.length === 0 ? <p className="text-sm text-muted-foreground">Nothing is low on stock.</p> : null}
          {low.data?.length ? (
            <Table aria-label="Low stock">
              <THead><tr><TH>Product</TH><TH>Location</TH><TH className="text-right">Available</TH><TH className="text-right">Reorder at</TH><TH className="text-right">Suggested order</TH></tr></THead>
              <tbody>
                {low.data.map((r) => (
                  <tr key={`${r.variant.id}-${r.location ?? "all"}`}>
                    <TD><Link className="hover:underline" href={`/inventory/stock/${r.variant.id}`}>{r.variant.label}</Link> <code className="text-xs">{r.variant.sku}</code></TD>
                    <TD>{r.location_name ?? "All locations"}</TD>
                    <TD className="text-right">{r.available}</TD><TD className="text-right">{r.reorder_point}</TD><TD className="text-right">{r.suggested_quantity}</TD>
                  </tr>
                ))}
              </tbody>
            </Table>
          ) : null}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle className="text-base">Movement history</CardTitle></CardHeader>
        <CardContent className="grid gap-3">
          <div className="flex flex-wrap gap-2">
            <Select aria-label="Movement type" className="w-48" value={kind} onChange={(e) => { setKind(e.target.value); setPage(1); }}>
              <option value="">All types</option>{KINDS.map((k) => <option key={k} value={k}>{k.replace("_", " ")}</option>)}
            </Select>
            <Select aria-label="Movement location" className="w-48" value={location} onChange={(e) => { setLocation(e.target.value); setPage(1); }}>
              <option value="">All locations</option>{(locations.data ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </Select>
            {can(me.permissions, "inventory.stock.export") ? (
              // Plain link: the API authenticates with same-origin cookies, and the CSV streams.
              <a className="ml-auto inline-flex h-10 items-center rounded-md border border-border px-4 text-sm" href={exportHref} download>Export CSV</a>
            ) : null}
          </div>
          <Table aria-label="Movements">
            <THead><tr><TH>When</TH><TH>Type</TH><TH>Product</TH><TH>Location</TH><TH className="text-right">Change</TH><TH>Reference</TH></tr></THead>
            <tbody>
              {(movements.data?.results ?? []).map((m) => (
                <tr key={m.id}>
                  <TD className="whitespace-nowrap text-xs">{formatDateTime(m.created_at)}</TD>
                  <TD>{m.kind.replace("_", " ")}</TD>
                  <TD>{m.variant.label} <code className="text-xs">{m.variant.sku}</code></TD>
                  <TD>{m.location_name}</TD>
                  <TD className="text-right">{m.on_hand_change ?? 0}{m.reserved_change ? ` (res ${m.reserved_change})` : ""}</TD>
                  <TD className="text-xs">{m.reference}</TD>
                </tr>
              ))}
            </tbody>
          </Table>
          <div className="flex items-center gap-2 text-sm">
            <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
            <Button size="sm" variant="outline" disabled={!movements.data?.next} onClick={() => setPage((p) => p + 1)}>Next</Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
