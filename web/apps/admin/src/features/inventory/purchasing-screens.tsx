"use client";

import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead, Textarea } from "@platform/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDate } from "@/lib/format";

import { type VariantRef, adminApi, errorText, useInventoryMutation, useLocations, usePurchaseOrder, usePurchaseOrders, useSuppliers } from "./api";
import { InventoryNav, VariantPicker, can } from "./shared";

// ---------------------------------------------------------------------------
// Suppliers
// ---------------------------------------------------------------------------
export function SuppliersScreen() {
  const { me } = useSession();
  const suppliers = useSuppliers();
  const [editing, setEditing] = useState<adminApi.Supplier | "new" | null>(null);
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <PageHeader title="Suppliers" description="Who you buy from, with their prices for your products."
        actions={can(me.permissions, "inventory.supplier.create") ? <Button onClick={() => setEditing("new")}>New supplier</Button> : null} />
      {editing ? <SupplierForm key={editing === "new" ? "new" : editing.id} supplier={editing === "new" ? null : editing} onDone={() => setEditing(null)} /> : null}
      {suppliers.data && suppliers.data.length === 0 ? <EmptyState>No suppliers yet.</EmptyState> : null}
      {suppliers.data?.length ? (
        <Table>
          <THead><tr><TH>Name</TH><TH>Contact</TH><TH>Lead time</TH><TH>Open orders</TH><TH><span className="sr-only">Actions</span></TH></tr></THead>
          <tbody>
            {suppliers.data.map((s) => (
              <tr key={s.id}>
                <TD className="font-medium">{s.name} {s.is_active ? null : <Badge>inactive</Badge>}</TD>
                <TD className="text-xs">{[s.contact_name, s.email, s.phone].filter(Boolean).join(" · ") || "—"}</TD>
                <TD>{s.lead_time_days != null ? `${s.lead_time_days} days` : "—"}</TD>
                <TD>{s.open_orders ?? 0}</TD>
                <TD className="text-right">{can(me.permissions, "inventory.supplier.edit") ? <Button size="sm" variant="outline" aria-label={`Edit ${s.name}`} onClick={() => setEditing(s)}>Edit</Button> : null}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </div>
  );
}

type SupplierItemRow = { variant: string; label: string; sku: string; supplier_sku: string; unit_cost: string };

function SupplierForm({ supplier, onDone }: { supplier: adminApi.Supplier | null; onDone: () => void }) {
  const [v, setV] = useState({
    name: supplier?.name ?? "", code: supplier?.code ?? "", contact_name: supplier?.contact_name ?? "", email: supplier?.email ?? "",
    phone: supplier?.phone ?? "", tax_id: supplier?.tax_id ?? "", payment_terms: supplier?.payment_terms ?? "",
    currency: supplier?.currency ?? "INR", address: supplier?.address ?? "", notes: supplier?.notes ?? "",
    lead_time_days: supplier?.lead_time_days != null ? String(supplier.lead_time_days) : "", is_active: supplier?.is_active ?? true,
  });
  const [items, setItems] = useState<SupplierItemRow[]>(
    ((supplier?.items ?? []) as unknown as SupplierItemRow[]).map((i) => ({ ...i, supplier_sku: i.supplier_sku ?? "", unit_cost: i.unit_cost ?? "" })),
  );
  const mut = useInventoryMutation(async (body: adminApi.SupplierWriteRequest) =>
    supplier ? (await adminApi.inventorySuppliersPartialUpdate(supplier.id, body)).data : (await adminApi.inventorySuppliersCreate(body)).data);
  const text = (k: keyof typeof v, label: string, type = "text") => (
    <FormField label={label} name={`sup-${k}`} type={type} value={String(v[k])} onChange={(e) => setV((s) => ({ ...s, [k]: e.target.value }))} />
  );
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">{supplier ? `Edit ${supplier.name}` : "New supplier"}</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={async (e) => {
          e.preventDefault();
          const body = {
            ...v, lead_time_days: v.lead_time_days === "" ? null : Number(v.lead_time_days),
            items: items.map((i) => ({ variant: i.variant, supplier_sku: i.supplier_sku, unit_cost: i.unit_cost === "" ? null : i.unit_cost })),
          } as unknown as adminApi.SupplierWriteRequest;
          await mut.mutateAsync(body).then(onDone, () => undefined);
        }}>
          {mut.error ? <Alert variant="destructive">{errorText(mut.error)}</Alert> : null}
          <div className="grid gap-4 md:grid-cols-3">
            {text("name", "Name")}{text("code", "Code")}{text("contact_name", "Contact person")}
            {text("email", "Email", "email")}{text("phone", "Phone")}{text("tax_id", "Tax id (GSTIN)")}
            {text("payment_terms", "Payment terms")}{text("currency", "Currency")}{text("lead_time_days", "Lead time (days)", "number")}
          </div>
          <Field label="Address" htmlFor="sup-address"><Textarea id="sup-address" value={v.address} onChange={(e) => setV((s) => ({ ...s, address: e.target.value }))} /></Field>
          <div className="grid gap-2">
            <span className="text-sm font-medium">Products and prices</span>
            {items.map((i, n) => (
              <div key={i.variant} className="flex flex-wrap items-center gap-2 text-sm">
                <span className="flex-1">{i.label} <code className="text-xs">{i.sku}</code></span>
                <Input aria-label={`Supplier SKU for ${i.sku}`} placeholder="Their SKU" className="w-32" value={i.supplier_sku} onChange={(e) => setItems((r) => r.map((x, j) => (j === n ? { ...x, supplier_sku: e.target.value } : x)))} />
                <Input aria-label={`Cost for ${i.sku}`} placeholder="Unit cost" inputMode="decimal" className="w-28" value={i.unit_cost} onChange={(e) => setItems((r) => r.map((x, j) => (j === n ? { ...x, unit_cost: e.target.value } : x)))} />
                <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${i.sku}`} onClick={() => setItems((r) => r.filter((_, j) => j !== n))}>✕</Button>
              </div>
            ))}
            <VariantPicker onPick={(p) => { if (!items.some((i) => i.variant === p.id)) setItems((r) => [...r, { variant: p.id, label: p.label, sku: p.sku, supplier_sku: "", unit_cost: "" }]); }} />
          </div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={v.is_active} onChange={(e) => setV((s) => ({ ...s, is_active: e.target.checked }))} /> Active</label>
          <div className="flex gap-2">
            <Button type="submit" disabled={mut.isPending || !v.name}>Save supplier</Button>
            <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Purchase orders
// ---------------------------------------------------------------------------
const PO_TONE = { draft: "neutral", ordered: "info", partially_received: "warning", received: "success", cancelled: "neutral" } as const;

export function PurchaseOrdersScreen() {
  const { me } = useSession();
  const [status, setStatus] = useState("");
  const orders = usePurchaseOrders(status || undefined);
  const [creating, setCreating] = useState(false);
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <PageHeader title="Purchase orders" description="Order stock from suppliers and receive it into a location."
        actions={can(me.permissions, "inventory.purchase_order.create") ? <Button onClick={() => setCreating(true)}>New purchase order</Button> : null} />
      {creating ? <NewPurchaseOrder onDone={() => setCreating(false)} /> : null}
      <Select aria-label="Status" className="w-56" value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">All statuses</option>
        {Object.keys(PO_TONE).map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
      </Select>
      {orders.data && orders.data.results.length === 0 ? <EmptyState>No purchase orders.</EmptyState> : null}
      {orders.data?.results.length ? (
        <Table>
          <THead><tr><TH>Number</TH><TH>Supplier</TH><TH>Deliver to</TH><TH>Status</TH><TH className="text-right">Total</TH><TH>Expected</TH></tr></THead>
          <tbody>
            {orders.data.results.map((po) => (
              <tr key={po.id}>
                <TD><Link className="font-medium hover:underline" href={`/inventory/purchase-orders/${po.id}`}>{po.number}</Link></TD>
                <TD>{po.supplier_name}</TD><TD>{po.location_name}</TD>
                <TD><Badge tone={PO_TONE[po.status as keyof typeof PO_TONE] ?? "neutral"}>{(po.status ?? "").replace("_", " ")}</Badge></TD>
                <TD className="text-right">{po.total} {po.currency}</TD>
                <TD>{po.expected_on ? formatDate(po.expected_on) : "—"}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </div>
  );
}

type POLine = { variant: VariantRef; quantity: string; unit_cost: string };

function NewPurchaseOrder({ onDone }: { onDone: () => void }) {
  const router = useRouter();
  const suppliers = useSuppliers();
  const locations = useLocations();
  const [supplier, setSupplier] = useState("");
  const [location, setLocation] = useState("");
  const [expected, setExpected] = useState("");
  const [lines, setLines] = useState<POLine[]>([]);
  const mut = useInventoryMutation(async (b: adminApi.PurchaseOrderWriteRequest) => (await adminApi.inventoryPurchaseOrdersCreate(b)).data);
  const sup = (suppliers.data ?? []).find((s) => s.id === supplier);
  const priceFor = (v: VariantRef) => ((sup?.items ?? []) as unknown as { variant: string; unit_cost: string | null }[]).find((i) => i.variant === v.id)?.unit_cost ?? "";
  const loc = location || (locations.data ?? []).find((l) => l.is_default)?.id || "";
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">New purchase order</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={async (e) => {
          e.preventDefault();
          await mut.mutateAsync({ supplier, location: loc, expected_on: expected || null, lines: lines.map((l) => ({ variant: l.variant.id, quantity: Number(l.quantity), unit_cost: l.unit_cost })) })
            .then((po) => { onDone(); router.push(`/inventory/purchase-orders/${po.id}`); }, () => undefined);
        }}>
          {mut.error ? <Alert variant="destructive">{errorText(mut.error)}</Alert> : null}
          <div className="grid gap-4 md:grid-cols-3">
            <Field label="Supplier" htmlFor="po-supplier"><Select id="po-supplier" value={supplier} onChange={(e) => setSupplier(e.target.value)}><option value="">Choose…</option>{(suppliers.data ?? []).filter((s) => s.is_active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select></Field>
            <Field label="Deliver to" htmlFor="po-location"><Select id="po-location" value={loc} onChange={(e) => setLocation(e.target.value)}>{(locations.data ?? []).filter((l) => l.is_active).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</Select></Field>
            <FormField label="Expected on" name="po-expected" type="date" value={expected} onChange={(e) => setExpected(e.target.value)} />
          </div>
          <div className="grid gap-2">
            {lines.map((l, i) => (
              <div key={l.variant.id} className="flex flex-wrap items-center gap-2 text-sm">
                <span className="flex-1">{l.variant.label} <code className="text-xs">{l.variant.sku}</code></span>
                <Input aria-label={`Quantity for ${l.variant.sku}`} type="number" min={1} className="w-24" value={l.quantity} onChange={(e) => setLines((r) => r.map((x, j) => (j === i ? { ...x, quantity: e.target.value } : x)))} />
                <Input aria-label={`Unit cost for ${l.variant.sku}`} inputMode="decimal" className="w-28" value={l.unit_cost} onChange={(e) => setLines((r) => r.map((x, j) => (j === i ? { ...x, unit_cost: e.target.value } : x)))} />
                <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${l.variant.sku}`} onClick={() => setLines((r) => r.filter((_, j) => j !== i))}>✕</Button>
              </div>
            ))}
            <VariantPicker onPick={(v) => { if (!lines.some((l) => l.variant.id === v.id)) setLines((r) => [...r, { variant: v, quantity: "1", unit_cost: priceFor(v) }]); }} />
          </div>
          <div className="flex gap-2">
            <Button type="submit" disabled={mut.isPending || !supplier || !loc || !lines.length}>Save draft</Button>
            <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

export function PurchaseOrderScreen({ id }: { id: string }) {
  const { me } = useSession();
  const po = usePurchaseOrder(id);
  const [received, setReceived] = useState(false);
  const act = useInventoryMutation(async (action: "place" | "cancel") =>
    action === "place" ? (await adminApi.inventoryPurchaseOrdersPlaceCreate(id)).data : (await adminApi.inventoryPurchaseOrdersCancelCreate(id)).data);
  if (po.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (po.isError) return <Alert variant="destructive">{po.error.message}</Alert>;
  const d = po.data;
  const approve = can(me.permissions, "inventory.purchase_order.approve");
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <div>
        <Link href="/inventory/purchase-orders" className="text-sm text-muted-foreground underline">← Purchase orders</Link>
        <PageHeader title={d.number} description={<>{d.supplier_name} → {d.location_name} · <Badge tone={PO_TONE[d.status as keyof typeof PO_TONE] ?? "neutral"}>{(d.status ?? "").replace("_", " ")}</Badge></>}
          actions={<>
            {approve && d.status === "draft" ? <Button disabled={act.isPending} onClick={() => act.mutate("place")}>Place order</Button> : null}
            {approve && (d.status === "draft" || d.status === "ordered") ? <Button variant="outline" disabled={act.isPending} onClick={() => { if (window.confirm(`Cancel ${d.number}?`)) act.mutate("cancel"); }}>Cancel order</Button> : null}
          </>} />
      </div>
      {act.error ? <Alert variant="destructive">{errorText(act.error)}</Alert> : null}
      {received ? <Alert variant="success">Goods received and added to stock.</Alert> : null}
      <Table aria-label="Order lines">
        <THead><tr><TH>Product</TH><TH className="text-right">Ordered</TH><TH className="text-right">Received</TH><TH className="text-right">Unit cost</TH></tr></THead>
        <tbody>
          {d.lines.map((l) => (
            <tr key={l.id}><TD>{l.variant.label} <code className="text-xs">{l.variant.sku}</code></TD><TD className="text-right">{l.quantity}</TD><TD className="text-right">{l.received_quantity}</TD><TD className="text-right">{l.unit_cost}</TD></tr>
          ))}
        </tbody>
      </Table>
      <p className="text-sm">Total: <strong>{d.total} {d.currency}</strong></p>
      {(d.status === "ordered" || d.status === "partially_received") && can(me.permissions, "inventory.receipt.create") ? <ReceiveGoods po={d} onReceived={() => setReceived(true)} /> : null}
      {d.receipts.length ? (
        <Card>
          <CardHeader><CardTitle className="text-base">Goods received</CardTitle></CardHeader>
          <CardContent className="grid gap-2 text-sm">
            {d.receipts.map((r) => (
              <p key={r.id}><strong>{r.number}</strong> · {formatDate(r.created_at)} · {r.lines.map((l) => `${l.sku} × ${l.quantity}${l.batch_number ? ` (batch ${l.batch_number})` : ""}`).join(", ")}</p>
            ))}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

function ReceiveGoods({ po, onReceived }: { po: adminApi.PurchaseOrder; onReceived: () => void }) {
  const open = po.lines.filter((l) => l.received_quantity < l.quantity);
  const [rows, setRows] = useState(() => Object.fromEntries(open.map((l) => [l.id, { quantity: String(l.quantity - l.received_quantity), batch_number: "", expires_on: "" }])));
  const [note, setNote] = useState("");
  const mut = useInventoryMutation(async (b: adminApi.ReceiveRequest) => (await adminApi.inventoryPurchaseOrdersReceiveCreate(po.id, b)).data);
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Receive goods</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          const lines = open.filter((l) => Number(rows[l.id]?.quantity) > 0).map((l) => {
            const r = rows[l.id]!;
            return { line: l.id, quantity: Number(r.quantity), ...(l.track_batches ? { batch_number: r.batch_number, expires_on: r.expires_on || null } : {}) };
          });
          await mut.mutateAsync({ note, lines }).then(onReceived, () => undefined);
        }}>
          {mut.error ? <Alert variant="destructive">{errorText(mut.error)}</Alert> : null}
          {open.map((l) => (
            <div key={l.id} className="flex flex-wrap items-center gap-2 text-sm">
              <span className="flex-1">{l.variant.label} <span className="text-xs text-muted-foreground">({l.quantity - l.received_quantity} outstanding)</span></span>
              <Input aria-label={`Receive quantity for ${l.variant.sku}`} type="number" min={0} className="w-24" value={rows[l.id]?.quantity ?? ""} onChange={(e) => setRows((r) => ({ ...r, [l.id]: { ...r[l.id]!, quantity: e.target.value } }))} />
              {l.track_batches ? (
                <>
                  <Input aria-label={`Batch for ${l.variant.sku}`} placeholder="Batch number" className="w-36" value={rows[l.id]?.batch_number ?? ""} onChange={(e) => setRows((r) => ({ ...r, [l.id]: { ...r[l.id]!, batch_number: e.target.value } }))} />
                  <Input aria-label={`Expiry for ${l.variant.sku}`} type="date" className="w-40" value={rows[l.id]?.expires_on ?? ""} onChange={(e) => setRows((r) => ({ ...r, [l.id]: { ...r[l.id]!, expires_on: e.target.value } }))} />
                </>
              ) : null}
            </div>
          ))}
          <FormField label="Note" name="grn-note" value={note} onChange={(e) => setNote(e.target.value)} />
          <div><Button type="submit" disabled={mut.isPending}>Receive</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}
