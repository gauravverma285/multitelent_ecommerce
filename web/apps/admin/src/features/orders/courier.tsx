"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { formatDateTime } from "@/lib/format";

import { bookPayload, callbackUrl, type CourierForm, emptyCourierForm, nothingToShip, problemActions, quotePayload, rateEta, shipmentActions } from "./courier-model";

type Order = adminApi.AdminOrderDetail;
type Shipment = adminApi.AdminShipment;

const ACCOUNTS = ["/api/v1/admin/integrations/accounts", "store-couriers"];
const PROBLEMS = ["/api/v1/admin/orders/delivery-problems"];
const SETTINGS = ["/api/v1/admin/integrations/courier-settings"];

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? `${f[0]}: ${f[1].join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

const money = (v: string | number | null | undefined, currency = "INR") =>
  v === null || v === undefined || v === "" ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency }).format(Number(v));

/** The store's own courier accounts that are ready to book with. */
export function useStoreCouriers(enabled = true) {
  return useQuery({
    queryKey: ACCOUNTS,
    enabled,
    queryFn: async ({ signal }) => (await adminApi.integrationsAccountsList({ owner: "store" }, { signal })).data.filter((a) => a.kind === "courier" && a.status === "active"),
  });
}

// ---------------------------------------------------------------------------
// Order page: book a courier
// ---------------------------------------------------------------------------
export function CourierShipForm({ order, accounts, onDone }: { order: Order; accounts: adminApi.IntegrationAccount[]; onDone: (o: Order) => void }) {
  const left = (l: Order["lines"][number]) => l.quantity - l.cancelled_quantity - l.shipped_quantity;
  const open = order.lines.filter((l) => l.requires_shipping && left(l) > 0);
  const [form, setForm] = useState<CourierForm>(() => emptyCourierForm(accounts[0]?.id ?? "", Object.fromEntries(open.map((l) => [l.id, left(l)]))));
  const [chosen, setChosen] = useState<string>("");
  const quote = useMutation({ mutationFn: async () => (await adminApi.ordersCourierRatesCreate(order.id, quotePayload(form))).data, onSuccess: (q) => setChosen(q.rates[0]?.code ?? "") });
  const book = useMutation({
    mutationFn: async () => (await adminApi.ordersCourierCreate(order.id, bookPayload(form, quote.data?.rates.find((r) => r.code === chosen)))).data,
    onSuccess: onDone,
  });
  const change = (patch: Partial<CourierForm>) => { setForm((f) => ({ ...f, ...patch })); quote.reset(); };
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Ship with a courier</CardTitle>
        <CardDescription>Compare your courier account&apos;s rates, book, and the courier collects the parcel. Cash on delivery orders are booked to collect what the customer owes.</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="grid gap-3" aria-label="Ship with a courier" onSubmit={(e) => { e.preventDefault(); book.mutate(); }}>
          {quote.error ?? book.error ? <Alert variant="destructive">{errText(quote.error ?? book.error)}</Alert> : null}
          <Field label="Courier account" htmlFor="courier-account">
            <Select id="courier-account" value={form.account} onChange={(e) => change({ account: e.target.value })}>
              {accounts.map((a) => <option key={a.id} value={a.id}>{a.label} ({a.provider_name}{a.mode === "test" ? ", test" : ""})</option>)}
            </Select>
          </Field>
          {open.map((l) => (
            <label key={l.id} className="flex items-center justify-between gap-3 text-sm">
              <span>{l.product_name}{l.variant_label ? ` (${l.variant_label})` : ""}</span>
              <Input type="number" min={0} max={left(l)} className="w-24" aria-label={`Courier quantity of ${l.sku}`}
                value={form.lines[l.id] ?? 0} onChange={(e) => change({ lines: { ...form.lines, [l.id]: Number(e.target.value) } })} />
            </label>
          ))}
          <div className="grid gap-3 md:grid-cols-4">
            <FormField label="Weight (g)" name="courier-weight" inputMode="numeric" placeholder="Account default" value={form.weight_g} onChange={(e) => change({ weight_g: e.target.value })} />
            <FormField label="Length (cm)" name="courier-length" inputMode="numeric" value={form.length_cm} onChange={(e) => change({ length_cm: e.target.value })} />
            <FormField label="Width (cm)" name="courier-width" inputMode="numeric" value={form.width_cm} onChange={(e) => change({ width_cm: e.target.value })} />
            <FormField label="Height (cm)" name="courier-height" inputMode="numeric" value={form.height_cm} onChange={(e) => change({ height_cm: e.target.value })} />
          </div>
          <div><Button type="button" variant="outline" disabled={!form.account || nothingToShip(form) || quote.isPending} onClick={() => quote.mutate()}>{quote.isPending ? "Asking the courier…" : "Get rates"}</Button></div>
          {quote.data ? (
            quote.data.rates.length ? (
              <fieldset className="grid gap-2">
                <legend className="mb-1 text-sm font-medium">
                  Couriers for {quote.data.parcel.weight_g} g{Number(quote.data.cod_amount) ? ` · collects ${money(quote.data.cod_amount, order.currency)} on delivery` : " · prepaid"}
                </legend>
                {quote.data.rates.map((r) => (
                  <label key={r.code} className="flex items-center gap-2 text-sm">
                    <input type="radio" name="courier-rate" value={r.code} checked={chosen === r.code} onChange={() => setChosen(r.code)} />
                    <span className="font-medium">{r.name}</span>
                    <span>{money(r.charge, order.currency)}</span>
                    <span className="text-muted-foreground">{rateEta(r)}</span>
                  </label>
                ))}
              </fieldset>
            ) : <Alert>No courier serves this address for this parcel.</Alert>
          ) : null}
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.pickup} onChange={(e) => setForm((f) => ({ ...f, pickup: e.target.checked }))} /> Ask the courier to collect it</label>
          <div><Button type="submit" disabled={!form.account || nothingToShip(form) || book.isPending || (quote.data !== undefined && !chosen)}>{book.isPending ? "Booking…" : "Book courier"}</Button></div>
          {!quote.data ? <p className="text-xs text-muted-foreground">Without rates, the account&apos;s own courier choice is used.</p> : null}
        </form>
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Order page: one shipment
// ---------------------------------------------------------------------------
export function ShipmentCard({ order, s, edit, onDone, onManual }: { order: Order; s: Shipment; edit: boolean; onDone: (o: Order) => void; onManual: (status: "out_for_delivery" | "delivered") => void }) {
  const acts = shipmentActions(s);
  const sid = s.id;
  const act = useMutation({
    mutationFn: async (what: "pickup" | "cancel" | "track" | "reattempt" | "return" | "received" | "received_no_restock") => {
      if (what === "pickup") return (await adminApi.ordersShipmentsPickupCreate(order.id, sid)).data;
      if (what === "cancel") return (await adminApi.ordersShipmentsCourierCancelCreate(order.id, sid)).data;
      if (what === "track") return (await adminApi.ordersShipmentsTrackCreate(order.id, sid)).data;
      if (what === "reattempt" || what === "return") return (await adminApi.ordersShipmentsNdrCreate(order.id, sid, { action: what, comment: window.prompt("Note for the courier (optional)") ?? "" })).data;
      return (await adminApi.ordersShipmentsReceivedBackCreate(order.id, sid, { restock: what === "received" })).data;
    },
    onSuccess: onDone,
  });
  const label = useMutation({ mutationFn: async () => (await adminApi.ordersShipmentsCourierLabelCreate(order.id, sid)).data, onSuccess: (l) => window.open(l.url, "_blank", "noopener") });
  const err = act.error ?? label.error;
  return (
    <div className="grid gap-2 rounded-md border border-border p-3 text-sm" aria-label={`Shipment ${s.number}`}>
      <div className="flex flex-wrap items-center gap-2">
        <strong>{s.number}</strong>
        <Badge tone={s.status === "delivered" ? "success" : ["delivery_failed", "rto_in_transit", "rto_delivered"].includes(s.status) ? "warning" : s.status === "cancelled" ? "neutral" : "info"}>{s.status_label}</Badge>
        <span className="text-muted-foreground">{[s.carrier, s.tracking_number].filter(Boolean).join(" · ")}</span>
      </div>
      {s.is_courier ? (
        <p className="text-xs text-muted-foreground">
          {s.courier_account_label}{s.courier_charge ? ` · charge ${money(s.courier_charge, order.currency)}` : ""}
          {Number(s.cod_amount) ? ` · collects ${money(s.cod_amount, order.currency)}` : " · prepaid"}
          {s.pickup_location ? ` · from ${s.pickup_location}` : ""}
          {s.pickup_scheduled_for ? ` · pickup ${formatDateTime(s.pickup_scheduled_for)}` : ""}
          {s.last_tracked_at ? ` · checked ${formatDateTime(s.last_tracked_at)}` : ""}
          {s.rto_received_at ? ` · received back ${formatDateTime(s.rto_received_at)}` : ""}
        </p>
      ) : null}
      {err ? <Alert variant="destructive">{errText(err)}</Alert> : null}
      <div className="flex flex-wrap gap-2">
        <a className="text-xs underline" href={`/api/v1/admin/orders/${order.id}/shipments/${s.id}/label`}>Packing label PDF</a>
        {acts.label ? <Button size="sm" variant="ghost" disabled={label.isPending} onClick={() => label.mutate()}>Courier label</Button> : null}
        {edit && acts.track ? <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate("track")}>Refresh tracking</Button> : null}
        {edit && acts.pickup ? <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate("pickup")}>Request pickup</Button> : null}
        {edit && acts.cancel ? <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => { if (window.confirm(`Cancel the courier booking for ${s.number}? The items go back to packed.`)) act.mutate("cancel"); }}>Cancel booking</Button> : null}
        {edit && acts.ndr ? (
          <>
            <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate("reattempt")}>Deliver again</Button>
            <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate("return")}>Return to store</Button>
          </>
        ) : null}
        {edit && acts.receivedBack ? (
          <>
            <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate("received")}>Received back (restock)</Button>
            <Button size="sm" variant="ghost" disabled={act.isPending} onClick={() => act.mutate("received_no_restock")}>Received back, damaged</Button>
          </>
        ) : null}
        {edit && !s.is_courier && s.status === "shipped" ? <Button size="sm" variant="outline" onClick={() => onManual("out_for_delivery")}>Out for delivery</Button> : null}
        {edit && !s.is_courier && s.status !== "delivered" ? <Button size="sm" variant="outline" onClick={() => onManual("delivered")}>Delivered {s.number}</Button> : null}
      </div>
      {s.tracking.length || s.staff_notes.length ? (
        <ol aria-label={`Tracking of ${s.number}`} className="grid gap-1 border-l border-border pl-3 text-xs">
          {[...s.tracking.map((t) => ({ ...t, staff: false })), ...s.staff_notes.map((t) => ({ ...t, staff: true }))]
            .sort((a, b) => (b.at ?? "").localeCompare(a.at ?? ""))
            .map((t, i) => (
              <li key={i}>
                <span className="text-muted-foreground">{t.at ? formatDateTime(t.at) : ""}</span> · {t.text}{t.location ? ` (${t.location})` : ""}
                {t.staff ? <Badge className="ml-2">staff</Badge> : null}
              </li>
            ))}
        </ol>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Delivery problems
// ---------------------------------------------------------------------------
export function DeliveryProblemsView() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: PROBLEMS, queryFn: async ({ signal }) => (await adminApi.ordersDeliveryProblemsList({ signal })).data });
  const [done, setDone] = useState("");
  const act = useMutation({
    mutationFn: async (v: { p: adminApi.DeliveryProblem; action: "reattempt" | "return" | "received_back" }) => {
      if (v.action === "received_back") return (await adminApi.ordersShipmentsReceivedBackCreate(v.p.order, v.p.shipment, { restock: window.confirm("Put the items back into stock? Cancel if they are damaged.") })).data;
      return (await adminApi.ordersShipmentsNdrCreate(v.p.order, v.p.shipment, { action: v.action, comment: window.prompt("Note for the courier (optional)") ?? "" })).data;
    },
    onSuccess: (_o, v) => {
      setDone(v.action === "reattempt" ? `Asked the courier to deliver ${v.p.number} again.` : v.action === "return" ? `Asked the courier to return ${v.p.number}.` : `${v.p.number} received back.`);
      void qc.invalidateQueries({ queryKey: PROBLEMS });
    },
  });
  const rows = list.data ?? [];
  return (
    <>
      <PageHeader title="Delivery problems" description="Courier parcels that could not be delivered or are coming back. Ask for another attempt, have it returned, or record it as received back." />
      {act.error ? <Alert variant="destructive">{errText(act.error)}</Alert> : null}
      {done ? <Alert variant="success">{done}</Alert> : null}
      {list.data && rows.length === 0 ? <EmptyState>No delivery problems. Failed courier deliveries and returned parcels appear here.</EmptyState> : null}
      {rows.length ? (
        <Table aria-label="Delivery problems">
          <THead><tr><TH>Shipment</TH><TH>Customer</TH><TH>Status</TH><TH>Courier says</TH><TH>Updated</TH><TH><span className="sr-only">Actions</span></TH></tr></THead>
          <tbody>
            {rows.map((p) => (
              <tr key={p.shipment}>
                <TD><Link className="font-medium hover:underline" href={`/orders/${p.order}`}>{p.number}</Link><span className="block text-xs text-muted-foreground">{p.carrier} · {p.tracking_number}</span></TD>
                <TD>{p.customer}</TD>
                <TD><Badge tone="warning">{p.status_label}</Badge></TD>
                <TD className="text-xs">{p.reason || p.provider_status}</TD>
                <TD className="whitespace-nowrap text-xs">{formatDateTime(p.updated_at)}</TD>
                <TD className="flex flex-wrap gap-1">
                  {problemActions(p.status).map((a) => (
                    <Button key={a} size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ p, action: a })}>
                      {a === "reattempt" ? "Deliver again" : a === "return" ? "Return to store" : "Received back"}
                    </Button>
                  ))}
                  {problemActions(p.status).length === 0 ? <span className="text-xs text-muted-foreground">On its way back</span> : null}
                </TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </>
  );
}

// ---------------------------------------------------------------------------
// Integrations: courier settings and the update address
// ---------------------------------------------------------------------------
export function CourierSettingsCard() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: SETTINGS, queryFn: async ({ signal }) => (await adminApi.integrationsCourierSettingsRetrieve({ signal })).data });
  const accounts = useStoreCouriers();
  const [saved, setSaved] = useState(false);
  if (!settings.data || !accounts.data) return null;
  return (
    <CourierSettingsForm key={JSON.stringify(settings.data)} initial={settings.data} accounts={accounts.data} saved={saved}
      onChange={() => setSaved(false)} onSaved={(d) => { setSaved(true); qc.setQueryData(SETTINGS, d); }} />
  );
}

function CourierSettingsForm({ initial, accounts, saved, onChange, onSaved }: {
  initial: adminApi.CourierSettings;
  accounts: adminApi.IntegrationAccount[];
  saved: boolean;
  onChange: () => void;
  onSaved: (d: adminApi.CourierSettings) => void;
}) {
  const [v, setRaw] = useState({
    default_account: initial.default_account ?? "",
    rates_at_checkout: initial.rates_at_checkout,
    checkout_pick: initial.checkout_pick,
    checkout_margin: initial.checkout_margin,
    sellers_may_use_store_courier: initial.sellers_may_use_store_courier,
  });
  const setV: typeof setRaw = (u) => { onChange(); setRaw(u); };
  const save = useMutation({ mutationFn: async () => (await adminApi.integrationsCourierSettingsPartialUpdate({ ...v, default_account: v.default_account || null })).data, onSuccess: onSaved });
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Courier settings</CardTitle>
        <CardDescription>Which account to use by default, and whether checkout charges what the courier quotes.</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="grid gap-4" aria-label="Courier settings" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          {save.error ? <Alert variant="destructive">{errText(save.error)}</Alert> : null}
          {saved && !save.error ? <Alert variant="success">Courier settings saved.</Alert> : null}
          <Field label="Default courier account" htmlFor="courier-default" hint={accounts.length ? undefined : "Connect, test and enable a courier account first."}>
            <Select id="courier-default" value={v.default_account} onChange={(e) => setV((s) => ({ ...s, default_account: e.target.value }))}>
              <option value="">None</option>
              {accounts.map((a) => <option key={a.id} value={a.id}>{a.label} ({a.provider_name})</option>)}
            </Select>
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={v.rates_at_checkout} onChange={(e) => setV((s) => ({ ...s, rates_at_checkout: e.target.checked }))} />
            Charge the courier&apos;s rate at checkout when no shipping zone matches
          </label>
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Rate to charge" htmlFor="courier-pick">
              <Select id="courier-pick" value={v.checkout_pick} onChange={(e) => setV((s) => ({ ...s, checkout_pick: e.target.value as typeof s.checkout_pick }))}>
                <option value="cheapest">Cheapest courier</option>
                <option value="fastest">Fastest courier</option>
              </Select>
            </Field>
            <FormField label="Add to the courier rate" name="courier-margin" inputMode="decimal" value={v.checkout_margin} hint="For packing. Free shipping above your threshold still applies; if the courier does not answer within 5 seconds, your flat fee is charged."
              onChange={(e) => setV((s) => ({ ...s, checkout_margin: e.target.value }))} />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={v.sellers_may_use_store_courier} onChange={(e) => setV((s) => ({ ...s, sellers_may_use_store_courier: e.target.checked }))} />
            Marketplace sellers may book with the default account (set where each seller ships from on the Sellers page)
          </label>
          <p className="text-xs text-muted-foreground">
            Tracking updates: in your courier&apos;s webhook settings enter{" "}
            <code>{callbackUrl("https://<your store domain>", initial.callback_url_path)}</code> and, as the token (x-api-key), the account&apos;s update token shown under Manage. Without it, tracking is checked every two hours.
          </p>
          <div><Button type="submit" disabled={save.isPending}>Save courier settings</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}

/** A courier account's token for tracking updates. */
export function CallbackToken({ account }: { account: adminApi.IntegrationAccount }) {
  const [shown, setShown] = useState(false);
  return (
    <div className="mt-4 grid gap-1 text-sm">
      <span className="font-medium">Tracking update token</span>
      <div className="flex flex-wrap items-center gap-2">
        <code className="rounded bg-muted px-2 py-1 text-xs" aria-label="Tracking update token">{shown ? account.callback_token : "•".repeat(12)}</code>
        <Button type="button" size="sm" variant="ghost" onClick={() => setShown((s) => !s)}>{shown ? "Hide" : "Show"}</Button>
      </div>
      <span className="text-xs text-muted-foreground">Enter it as the webhook token (x-api-key) in your courier account, with the update address from Courier settings.</span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sellers: the seller's pickup location in the store's courier account
// ---------------------------------------------------------------------------
export function SellerCourierPickup({ seller, onSaved }: { seller: adminApi.SellerAdmin; onSaved: () => void }) {
  const [v, setV] = useState({ courier_pickup_location: seller.courier_pickup_location ?? "", courier_pickup_postcode: seller.courier_pickup_postcode ?? "" });
  const save = useMutation({ mutationFn: async () => (await adminApi.marketplaceSellersCourierPickupCreate(seller.id, v)).data, onSuccess: onSaved });
  return (
    <form className="mt-2 grid gap-2 rounded-md border border-border p-2" aria-label={`Courier pickup of ${seller.display_name}`} onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      {save.error ? <Alert variant="destructive">{errText(save.error)}</Alert> : null}
      {save.isSuccess ? <Alert variant="success">Pickup saved.</Alert> : null}
      <div className="grid gap-2 md:grid-cols-2">
        <FormField label="Pickup location name" name={`pickup-loc-${seller.id}`} value={v.courier_pickup_location} hint="As added in your courier account" onChange={(e) => setV((s) => ({ ...s, courier_pickup_location: e.target.value }))} />
        <FormField label="Pickup PIN code" name={`pickup-pin-${seller.id}`} inputMode="numeric" value={v.courier_pickup_postcode} onChange={(e) => setV((s) => ({ ...s, courier_pickup_postcode: e.target.value }))} />
      </div>
      <div><Button type="submit" size="sm" variant="outline" disabled={save.isPending}>Save pickup</Button></div>
    </form>
  );
}
