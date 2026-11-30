"use client";

import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import { type VariantRef, adminApi, errorText, useCounts, useInventoryMutation, useLocations, useTransfers } from "./api";
import { InventoryNav, VariantPicker, can } from "./shared";

type Line = { variant: VariantRef; quantity: string };

function LinesEditor({ lines, setLines, quantityLabel }: { lines: Line[]; setLines: (l: Line[]) => void; quantityLabel: string }) {
  return (
    <div className="grid gap-2">
      {lines.map((l, i) => (
        <div key={l.variant.id} className="flex items-center gap-2 text-sm">
          <span className="flex-1">{l.variant.label} <code className="text-xs">{l.variant.sku}</code></span>
          <Input aria-label={`${quantityLabel} for ${l.variant.sku}`} type="number" min={0} className="w-24" value={l.quantity}
            onChange={(e) => setLines(lines.map((x, j) => (j === i ? { ...x, quantity: e.target.value } : x)))} />
          <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${l.variant.sku}`} onClick={() => setLines(lines.filter((_, j) => j !== i))}>✕</Button>
        </div>
      ))}
      <VariantPicker onPick={(v) => { if (!lines.some((l) => l.variant.id === v.id)) setLines([...lines, { variant: v, quantity: "1" }]); }} />
    </div>
  );
}

const TONE = { draft: "neutral", in_transit: "info", received: "success", cancelled: "warning" } as const;

export function TransfersScreen() {
  const { me } = useSession();
  const transfers = useTransfers();
  const locations = useLocations();
  const [creating, setCreating] = useState(false);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [note, setNote] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const create = useInventoryMutation(async (b: adminApi.TransferWriteRequest) => (await adminApi.inventoryTransfersCreate(b)).data);
  const act = useInventoryMutation(async (v: { id: string; action: "dispatch" | "receive" | "cancel" }) => {
    if (v.action === "dispatch") return (await adminApi.inventoryTransfersDispatchCreate(v.id)).data;
    if (v.action === "receive") return (await adminApi.inventoryTransfersReceiveCreate(v.id, {})).data;
    return (await adminApi.inventoryTransfersCancelCreate(v.id)).data;
  });
  const active = (locations.data ?? []).filter((l) => l.is_active);
  const canEdit = can(me.permissions, "inventory.transfer.edit");
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <PageHeader title="Transfers" description="Move stock between locations. Stock leaves the source on dispatch and arrives when received."
        actions={can(me.permissions, "inventory.transfer.create") ? <Button onClick={() => setCreating(true)}>New transfer</Button> : null} />
      {creating ? (
        <Card>
          <CardHeader><CardTitle className="text-base">New transfer</CardTitle></CardHeader>
          <CardContent>
            <form className="grid gap-4" onSubmit={async (e) => {
              e.preventDefault();
              await create.mutateAsync({ from_location: from, to_location: to, note, lines: lines.map((l) => ({ variant: l.variant.id, quantity: Number(l.quantity) })) })
                .then(() => { setCreating(false); setLines([]); setNote(""); }, () => undefined);
            }}>
              {create.error ? <Alert variant="destructive">{errorText(create.error)}</Alert> : null}
              <div className="grid gap-4 md:grid-cols-3">
                <Field label="From" htmlFor="tr-from"><Select id="tr-from" value={from} onChange={(e) => setFrom(e.target.value)}><option value="">Choose…</option>{active.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</Select></Field>
                <Field label="To" htmlFor="tr-to"><Select id="tr-to" value={to} onChange={(e) => setTo(e.target.value)}><option value="">Choose…</option>{active.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</Select></Field>
                <FormField label="Note" name="tr-note" value={note} onChange={(e) => setNote(e.target.value)} />
              </div>
              <LinesEditor lines={lines} setLines={setLines} quantityLabel="Quantity" />
              <div className="flex gap-2">
                <Button type="submit" disabled={create.isPending || !from || !to || !lines.length}>Create transfer</Button>
                <Button type="button" variant="ghost" onClick={() => setCreating(false)}>Cancel</Button>
              </div>
            </form>
          </CardContent>
        </Card>
      ) : null}
      {act.error ? <Alert variant="destructive">{errorText(act.error)}</Alert> : null}
      {transfers.data && transfers.data.results.length === 0 ? <EmptyState>No transfers yet.</EmptyState> : null}
      {transfers.data?.results.length ? (
        <Table>
          <THead><tr><TH>Number</TH><TH>Route</TH><TH>Items</TH><TH>Status</TH><TH>Created</TH><TH><span className="sr-only">Actions</span></TH></tr></THead>
          <tbody>
            {transfers.data.results.map((t) => (
              <tr key={t.id}>
                <TD className="font-medium">{t.number}</TD>
                <TD>{t.from_location_name} → {t.to_location_name}</TD>
                <TD className="text-xs">{t.lines.map((l) => `${l.variant.sku} × ${l.quantity}${l.received_quantity ? ` (${l.received_quantity} received)` : ""}`).join(", ")}</TD>
                <TD><Badge tone={TONE[t.status as keyof typeof TONE] ?? "neutral"}>{(t.status ?? "").replace("_", " ")}</Badge></TD>
                <TD className="text-xs">{formatDateTime(t.created_at)}</TD>
                <TD className="flex gap-1">
                  {canEdit && t.status === "draft" ? <Button size="sm" variant="outline" onClick={() => act.mutate({ id: t.id, action: "dispatch" })}>Dispatch {t.number}</Button> : null}
                  {canEdit && t.status === "in_transit" ? <Button size="sm" variant="outline" onClick={() => act.mutate({ id: t.id, action: "receive" })}>Receive {t.number}</Button> : null}
                  {canEdit && (t.status === "draft" || t.status === "in_transit") ? <Button size="sm" variant="ghost" onClick={() => { if (window.confirm(`Cancel ${t.number}?`)) act.mutate({ id: t.id, action: "cancel" }); }}>Cancel</Button> : null}
                </TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </div>
  );
}

export function CountsScreen() {
  const { me } = useSession();
  const counts = useCounts();
  const locations = useLocations();
  const [location, setLocation] = useState("");
  const [note, setNote] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const create = useInventoryMutation(async (b: adminApi.CountWriteRequest) => (await adminApi.inventoryCountsCreate(b)).data);
  const loc = location || (locations.data ?? []).find((l) => l.is_default)?.id || "";
  return (
    <div className="grid gap-6">
      <InventoryNav />
      <PageHeader title="Stock counts" description="Record what you counted. Differences are applied to stock and kept in the history." />
      {can(me.permissions, "inventory.count.create") ? (
        <Card>
          <CardHeader><CardTitle className="text-base">New count</CardTitle></CardHeader>
          <CardContent>
            <form className="grid gap-4" onSubmit={async (e) => {
              e.preventDefault();
              await create.mutateAsync({ location: loc, note, lines: lines.map((l) => ({ variant: l.variant.id, counted: Number(l.quantity) })) })
                .then(() => { setLines([]); setNote(""); }, () => undefined);
            }}>
              {create.error ? <Alert variant="destructive">{errorText(create.error)}</Alert> : null}
              {create.isSuccess ? <Alert variant="success">Count {create.data.number} recorded.</Alert> : null}
              <div className="grid gap-4 md:grid-cols-2">
                <Field label="Location" htmlFor="count-location">
                  <Select id="count-location" value={loc} onChange={(e) => setLocation(e.target.value)}>{(locations.data ?? []).filter((l) => l.is_active).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</Select>
                </Field>
                <FormField label="Note" name="count-note" value={note} onChange={(e) => setNote(e.target.value)} />
              </div>
              <LinesEditor lines={lines} setLines={setLines} quantityLabel="Counted" />
              <div><Button type="submit" disabled={create.isPending || !loc || !lines.length}>Record count</Button></div>
            </form>
          </CardContent>
        </Card>
      ) : null}
      {counts.data?.results.length ? (
        <Table>
          <THead><tr><TH>Number</TH><TH>Location</TH><TH>Differences</TH><TH>When</TH></tr></THead>
          <tbody>
            {counts.data.results.map((c) => (
              <tr key={c.id}>
                <TD className="font-medium">{c.number}</TD><TD>{c.location_name}</TD>
                <TD className="text-xs">{c.lines.map((l) => `${l.variant.sku}: ${l.expected} → ${l.counted}`).join(", ")}</TD>
                <TD className="text-xs">{formatDateTime(c.created_at)}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </div>
  );
}
