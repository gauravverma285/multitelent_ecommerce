"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, PageHeader, Select, Table, TD, TH, THead, cn } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { SellerCourierPickup } from "@/features/orders/courier";
import { OrdersNav } from "@/features/orders/orders-screens";
import { formatDateTime } from "@/lib/format";

const M = "/api/v1/admin/marketplace";
const can = (perms: readonly string[], p: string) => perms.includes(p);
const money = (v: string | number | null | undefined) =>
  v === null || v === undefined ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(v));

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? `${f[0]}: ${f[1].join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

const SELLER_TONE: Record<string, "neutral" | "success" | "warning" | "danger" | "info"> = {
  pending: "warning",
  approved: "success",
  rejected: "neutral",
  suspended: "danger",
};

function Pager({ page, count, onPage }: { page: number; count: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(count / 25));
  if (pages <= 1) return null;
  return (
    <nav aria-label="Pagination" className="flex items-center gap-2 text-sm">
      <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
      <span>Page {page} of {pages}</span>
      <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</Button>
    </nav>
  );
}

export function MarketplaceNav() {
  const { me } = useSession();
  const path = usePathname();
  const tabs = [
    { href: "/marketplace", label: "Settings", p: "marketplace.settings.manage_settings", exact: true },
    { href: "/marketplace/sellers", label: "Sellers", p: "marketplace.seller.view" },
    { href: "/marketplace/products", label: "Product approvals", p: "marketplace.product.approve" },
    { href: "/marketplace/commission", label: "Commission", p: "marketplace.commission.view" },
    { href: "/marketplace/payouts", label: "Payouts", p: "marketplace.payout.view" },
    { href: "/marketplace/orders", label: "Seller orders", p: "orders.order.view" },
  ];
  return (
    <nav aria-label="Marketplace" className="flex flex-wrap gap-1 border-b border-border">
      {tabs.filter((t) => can(me.permissions, t.p)).map((t) => {
        const active = t.exact ? path === t.href : path.startsWith(t.href);
        return (
          <Link key={t.href} href={t.href} aria-current={active ? "page" : undefined}
            className={cn("-mb-px border-b-2 px-3 py-2 text-sm", active ? "border-primary font-medium" : "border-transparent text-muted-foreground hover:text-foreground")}>
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}

/** Shown on every marketplace tab while it is switched off (the API answers 404 then). */
function useActive() {
  return useQuery({ queryKey: [M, "settings"], queryFn: async ({ signal }) => (await adminApi.marketplaceSettingsRetrieve({ signal })).data, retry: false });
}

function OffNotice() {
  return <Alert>The marketplace is switched off. Turn it on under <Link className="underline" href="/marketplace">Settings</Link> to manage sellers.</Alert>;
}

// ---------------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------------
export function MarketplaceSettingsScreen() {
  const qc = useQueryClient();
  const settings = useActive();
  const [form, setForm] = useState<{ type: string; value: string; approval: boolean } | null>(null);
  const save = useMutation({
    mutationFn: async (body: adminApi.PatchedSettingsWriteRequest) => (await adminApi.marketplaceSettingsPartialUpdate(body)).data,
    onSuccess: (s) => { qc.setQueryData([M, "settings"], s); setForm(null); void qc.invalidateQueries({ queryKey: [M] }); },
  });
  const s = settings.data;
  const f = form ?? (s ? { type: s.default_commission_type, value: s.default_commission_value, approval: s.require_product_approval } : null);
  return (
    <div className="grid gap-6">
      <MarketplaceNav />
      <PageHeader title="Marketplace" description="Let independent sellers list products in your store. You keep a commission on each sale." />
      {settings.isError ? <Alert variant="destructive">{errText(settings.error)}</Alert> : null}
      {save.error ? <Alert variant="destructive">{errText(save.error)}</Alert> : null}
      {save.isSuccess ? <Alert variant="success">Saved.</Alert> : null}
      {s && f ? (
        <>
          <Card>
            <CardHeader><CardTitle className="text-base">Marketplace mode</CardTitle></CardHeader>
            <CardContent className="grid gap-3 text-sm">
              {!s.module_enabled ? (
                <Alert>Multi-vendor is not enabled. Enable it under <Link className="underline" href="/modules">Modules</Link> (your plan must include it) first.</Alert>
              ) : null}
              <p>Status: <Badge tone={s.enabled ? "success" : "neutral"}>{s.enabled ? "On" : "Off"}</Badge></p>
              <p className="text-muted-foreground">While it is off, seller applications, seller accounts and seller products are hidden. Nothing is deleted.</p>
              <div>
                <Button disabled={save.isPending || (!s.enabled && !s.module_enabled)} variant={s.enabled ? "outline" : "default"}
                  onClick={() => { if (!s.enabled || window.confirm("Turn the marketplace off? Seller products will be hidden from the store.")) save.mutate({ enabled: !s.enabled }); }}>
                  {s.enabled ? "Turn marketplace off" : "Turn marketplace on"}
                </Button>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-base">Defaults</CardTitle></CardHeader>
            <CardContent>
              <form className="grid max-w-md gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate({ default_commission_type: f.type, default_commission_value: f.value, require_product_approval: f.approval }); }}>
                <Field label="Default commission" htmlFor="mp-type">
                  <Select id="mp-type" value={f.type} onChange={(e) => setForm({ ...f, type: e.target.value })}>
                    <option value="percentage">Percentage of the sale</option>
                    <option value="fixed">Fixed amount per unit</option>
                  </Select>
                </Field>
                <FormField label={f.type === "percentage" ? "Commission (%)" : "Commission per unit (₹)"} name="mp-value" inputMode="decimal" value={f.value} onChange={(e) => setForm({ ...f, value: e.target.value })} />
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={f.approval} onChange={(e) => setForm({ ...f, approval: e.target.checked })} />
                  Review seller products before they go live
                </label>
                <div><Button type="submit" disabled={save.isPending}>Save defaults</Button></div>
              </form>
            </CardContent>
          </Card>
        </>
      ) : settings.isPending ? <p className="text-sm text-muted-foreground">Loading…</p> : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sellers
// ---------------------------------------------------------------------------
export function SellersScreen() {
  const { me } = useSession();
  const qc = useQueryClient();
  const active = useActive();
  const [status, setStatus] = useState("pending");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const params = { status: status || undefined, page };
  const on = active.data?.enabled === true;
  const sellers = useQuery({ queryKey: [M, "sellers", params], enabled: on, queryFn: async ({ signal }) => (await adminApi.marketplaceSellersList(params, { signal })).data, placeholderData: (p) => p });
  const act = useMutation({
    mutationFn: async (v: { id: string; op: "approve" | "reject" | "suspend" | "reactivate"; reason?: string }) => {
      if (v.op === "approve") return (await adminApi.marketplaceSellersApproveCreate(v.id)).data;
      if (v.op === "reactivate") return (await adminApi.marketplaceSellersReactivateCreate(v.id)).data;
      if (v.op === "reject") return (await adminApi.marketplaceSellersRejectCreate(v.id, { reason: v.reason ?? "" })).data;
      return (await adminApi.marketplaceSellersSuspendCreate(v.id, { reason: v.reason ?? "" })).data;
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: [M, "sellers"] }),
  });
  const approve = can(me.permissions, "marketplace.seller.approve");
  const edit = can(me.permissions, "marketplace.seller.edit");
  const rows = sellers.data?.results ?? [];
  return (
    <div className="grid gap-6">
      <MarketplaceNav />
      <PageHeader title="Sellers" description="Review applications and manage seller accounts. Approved sellers get an email to set their password." />
      {active.data && !on ? <OffNotice /> : null}
      {on ? (
        <>
          <Select aria-label="Status" className="w-52" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
            <option value="">All</option>
            <option value="pending">Applications</option>
            <option value="approved">Approved</option>
            <option value="suspended">Suspended</option>
            <option value="rejected">Rejected</option>
          </Select>
          {act.error ? <Alert variant="destructive">{errText(act.error)}</Alert> : null}
          {act.isSuccess ? <Alert variant="success">{act.data.display_name} is now {act.data.status}.</Alert> : null}
          {sellers.data && rows.length === 0 ? <EmptyState>No sellers here.</EmptyState> : null}
          {rows.length ? (
            <Table>
              <THead><tr><TH>Seller</TH><TH>Contact</TH><TH>Status</TH><TH>Rating</TH><TH className="text-right">Available</TH><TH><span className="sr-only">Actions</span></TH></tr></THead>
              <tbody>
                {rows.map((s) => (
                  <tr key={s.id} className="align-top">
                    <TD>
                      <button type="button" className="font-medium hover:underline" aria-expanded={open === s.id} onClick={() => setOpen(open === s.id ? null : s.id)}>{s.display_name}</button>
                      <span className="block text-xs text-muted-foreground">{s.business_name} · applied {formatDateTime(s.created_at)}</span>
                      {open === s.id ? (
                        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
                          <dt className="text-muted-foreground">GSTIN</dt><dd>{s.gstin || "—"}</dd>
                          <dt className="text-muted-foreground">PAN</dt><dd>{s.pan}</dd>
                          <dt className="text-muted-foreground">Bank</dt><dd>{s.bank_account_name} · {s.bank_ifsc} · {s.bank_account}</dd>
                          <dt className="text-muted-foreground">Pickup</dt><dd>{Object.values((s.pickup_address ?? {}) as Record<string, string>).filter(Boolean).join(", ")}</dd>
                          {s.description ? <><dt className="text-muted-foreground">About</dt><dd>{s.description}</dd></> : null}
                          {s.rejection_reason ? <><dt className="text-muted-foreground">Reason</dt><dd>{s.rejection_reason}</dd></> : null}
                          <dt className="text-muted-foreground">Courier pickup</dt><dd>{s.courier_pickup_location ? `${s.courier_pickup_location} (${s.courier_pickup_postcode})` : "Not set"}</dd>
                        </dl>
                      ) : null}
                      {open === s.id && edit && s.status === "approved" ? <SellerCourierPickup seller={s} onSaved={() => void qc.invalidateQueries({ queryKey: [M, "sellers"] })} /> : null}
                    </TD>
                    <TD className="text-xs">{s.contact_name}<span className="block">{s.email}</span><span className="block">{s.phone}</span></TD>
                    <TD><Badge tone={SELLER_TONE[s.status ?? "pending"] ?? "neutral"}>{s.status}</Badge></TD>
                    <TD className="text-xs">{s.rating.count ? `${s.rating.average} ★ (${s.rating.count})` : "—"}</TD>
                    <TD className="text-right">{money(s.balance.available)}<span className="block text-xs text-muted-foreground">held {money(s.balance.held)}</span></TD>
                    <TD>
                      <div className="flex flex-wrap justify-end gap-1">
                        {approve && s.status === "pending" ? (
                          <>
                            <Button size="sm" disabled={act.isPending} onClick={() => act.mutate({ id: s.id, op: "approve" })}>Approve</Button>
                            <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => { const r = window.prompt("Reason (emailed to nobody; kept on record)", "Incomplete documents"); if (r !== null) act.mutate({ id: s.id, op: "reject", reason: r }); }}>Reject</Button>
                          </>
                        ) : null}
                        {edit && s.status === "approved" ? <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => { const r = window.prompt("Reason for suspending (signs the seller out and hides their products)"); if (r !== null) act.mutate({ id: s.id, op: "suspend", reason: r }); }}>Suspend</Button> : null}
                        {edit && s.status === "suspended" ? <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: s.id, op: "reactivate" })}>Reactivate</Button> : null}
                      </div>
                    </TD>
                  </tr>
                ))}
              </tbody>
            </Table>
          ) : null}
          <Pager page={page} count={sellers.data?.count ?? 0} onPage={setPage} />
        </>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Product approvals
// ---------------------------------------------------------------------------
export function ProductApprovalsScreen() {
  const qc = useQueryClient();
  const active = useActive();
  const on = active.data?.enabled === true;
  const [status, setStatus] = useState("pending");
  const [page, setPage] = useState(1);
  const params = { approval_status: status, page };
  const products = useQuery({ queryKey: [M, "products", params], enabled: on, queryFn: async ({ signal }) => (await adminApi.marketplaceProductApprovalsList(params, { signal })).data, placeholderData: (p) => p });
  const review = useMutation({
    mutationFn: async (v: { id: string; approve: boolean; reason?: string }) =>
      v.approve ? (await adminApi.marketplaceProductApprovalsApproveCreate(v.id)).data : (await adminApi.marketplaceProductApprovalsRejectCreate(v.id, { reason: v.reason ?? "" })).data,
    onSuccess: () => void qc.invalidateQueries({ queryKey: [M, "products"] }),
  });
  const rows = products.data?.results ?? [];
  return (
    <div className="grid gap-6">
      <MarketplaceNav />
      <PageHeader title="Product approvals" description="Seller products wait here until you approve them. Edits by the seller send a product back for review." />
      {active.data && !on ? <OffNotice /> : null}
      {on ? (
        <>
          <Select aria-label="Approval status" className="w-52" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
            <option value="pending">Waiting for review</option>
            <option value="rejected">Rejected</option>
            <option value="approved">Approved</option>
          </Select>
          {review.error ? <Alert variant="destructive">{errText(review.error)}</Alert> : null}
          {review.isSuccess ? <Alert variant="success">{review.data.name} {review.data.approval_status}.</Alert> : null}
          {products.data && rows.length === 0 ? <EmptyState>Nothing to review.</EmptyState> : null}
          {rows.length ? (
            <Table>
              <THead><tr><TH>Product</TH><TH>Seller</TH><TH>Status</TH><TH className="text-right">Price</TH><TH>Updated</TH><TH><span className="sr-only">Actions</span></TH></tr></THead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.id}>
                    <TD><Link className="font-medium hover:underline" href={`/catalog/products/${p.id}`}>{p.name}</Link>{p.rejection_reason ? <span className="block text-xs text-muted-foreground">{p.rejection_reason}</span> : null}</TD>
                    <TD>{p.seller_name}</TD>
                    <TD className="text-xs">{p.status}</TD>
                    <TD className="text-right">{money(p.price)}</TD>
                    <TD className="whitespace-nowrap text-xs">{formatDateTime(p.updated_at)}</TD>
                    <TD>
                      <div className="flex justify-end gap-1">
                        {p.approval_status !== "approved" ? <Button size="sm" disabled={review.isPending} onClick={() => review.mutate({ id: p.id, approve: true })}>Approve</Button> : null}
                        {p.approval_status !== "rejected" ? <Button size="sm" variant="outline" disabled={review.isPending} onClick={() => { const r = window.prompt("What should the seller fix?", "Please add clear photos"); if (r !== null) review.mutate({ id: p.id, approve: false, reason: r }); }}>Reject</Button> : null}
                      </div>
                    </TD>
                  </tr>
                ))}
              </tbody>
            </Table>
          ) : null}
          <Pager page={page} count={products.data?.count ?? 0} onPage={setPage} />
        </>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Commission rules
// ---------------------------------------------------------------------------
export function CommissionScreen() {
  const { me } = useSession();
  const qc = useQueryClient();
  const active = useActive();
  const on = active.data?.enabled === true;
  const rules = useQuery({ queryKey: [M, "rules"], enabled: on, queryFn: async ({ signal }) => (await adminApi.marketplaceCommissionRulesList({ signal })).data });
  const sellers = useQuery({ queryKey: [M, "sellers", "approved-all"], enabled: on, queryFn: async ({ signal }) => (await adminApi.marketplaceSellersList({ status: "approved", page_size: 100 }, { signal })).data });
  const cats = useQuery({ queryKey: ["/api/v1/admin/catalog/categories"], enabled: on, queryFn: async ({ signal }) => (await adminApi.catalogCategoriesList({ signal })).data });
  const [scope, setScope] = useState<"seller" | "category" | "product">("seller");
  const [target, setTarget] = useState("");
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<"percentage" | "fixed">("percentage");
  const [value, setValue] = useState("");
  const found = useQuery({ queryKey: ["/api/v1/admin/catalog/products", { q }], enabled: on && scope === "product" && q.length > 1, queryFn: async ({ signal }) => (await adminApi.catalogProductsList({ q }, { signal })).data });
  const create = useMutation({
    mutationFn: async () => (await adminApi.marketplaceCommissionRulesCreate({ scope, commission_type: kind, value, [scope]: target || null })).data,
    onSuccess: () => { setTarget(""); setValue(""); void qc.invalidateQueries({ queryKey: [M, "rules"] }); },
  });
  const remove = useMutation({ mutationFn: async (id: string) => adminApi.marketplaceCommissionRulesDestroy(id), onSuccess: () => void qc.invalidateQueries({ queryKey: [M, "rules"] }) });
  const editable = can(me.permissions, "marketplace.commission.edit");
  return (
    <div className="grid gap-6">
      <MarketplaceNav />
      <PageHeader title="Commission" description={`The most specific rule wins: product, then seller, then category (deepest first), then the store default${active.data ? ` (${active.data.default_commission_value}${active.data.default_commission_type === "percentage" ? "%" : " ₹ per unit"})` : ""}.`} />
      {active.data && !on ? <OffNotice /> : null}
      {create.error ?? remove.error ? <Alert variant="destructive">{errText(create.error ?? remove.error)}</Alert> : null}
      {on && rules.data ? (
        rules.data.length ? (
          <Table>
            <THead><tr><TH>Applies to</TH><TH>Target</TH><TH className="text-right">Commission</TH><TH><span className="sr-only">Actions</span></TH></tr></THead>
            <tbody>
              {rules.data.map((r) => (
                <tr key={r.id}>
                  <TD className="capitalize">{r.scope}</TD>
                  <TD>{r.target_name}</TD>
                  <TD className="text-right">{r.commission_type === "percentage" ? `${r.value}%` : `${money(r.value)} / unit`}</TD>
                  <TD className="text-right">{editable ? <Button size="sm" variant="outline" onClick={() => { if (window.confirm("Delete this rule?")) remove.mutate(r.id); }}>Delete</Button> : null}</TD>
                </tr>
              ))}
            </tbody>
          </Table>
        ) : <EmptyState>No rules yet: every sale uses the store default.</EmptyState>
      ) : null}
      {on && editable ? (
        <Card>
          <CardHeader><CardTitle className="text-base">Add a rule</CardTitle></CardHeader>
          <CardContent>
            <form className="grid max-w-md gap-4" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
              <Field label="Applies to" htmlFor="rule-scope">
                <Select id="rule-scope" value={scope} onChange={(e) => { setScope(e.target.value as typeof scope); setTarget(""); }}>
                  <option value="seller">A seller</option>
                  <option value="category">A category</option>
                  <option value="product">A product</option>
                </Select>
              </Field>
              {scope === "seller" ? (
                <Field label="Seller" htmlFor="rule-target">
                  <Select id="rule-target" value={target} onChange={(e) => setTarget(e.target.value)}>
                    <option value="">Choose…</option>
                    {(sellers.data?.results ?? []).map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
                  </Select>
                </Field>
              ) : scope === "category" ? (
                <Field label="Category" htmlFor="rule-target">
                  <Select id="rule-target" value={target} onChange={(e) => setTarget(e.target.value)}>
                    <option value="">Choose…</option>
                    {(cats.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </Select>
                </Field>
              ) : (
                <>
                  <FormField label="Find a product" name="rule-q" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a name or SKU" />
                  <Field label="Product" htmlFor="rule-target">
                    <Select id="rule-target" value={target} onChange={(e) => setTarget(e.target.value)}>
                      <option value="">Choose…</option>
                      {(found.data?.results ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                    </Select>
                  </Field>
                </>
              )}
              <Field label="Type" htmlFor="rule-kind">
                <Select id="rule-kind" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
                  <option value="percentage">Percentage of the sale</option>
                  <option value="fixed">Fixed amount per unit</option>
                </Select>
              </Field>
              <FormField label={kind === "percentage" ? "Commission (%)" : "Per unit (₹)"} name="rule-value" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} />
              <div><Button type="submit" disabled={create.isPending || !target || !value}>Add rule</Button></div>
            </form>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Payouts
// ---------------------------------------------------------------------------
export function PayoutsScreen() {
  const { me } = useSession();
  const qc = useQueryClient();
  const active = useActive();
  const on = active.data?.enabled === true;
  const [page, setPage] = useState(1);
  const payouts = useQuery({ queryKey: [M, "payouts", page], enabled: on, queryFn: async ({ signal }) => (await adminApi.marketplacePayoutsList({ page }, { signal })).data, placeholderData: (p) => p });
  const sellers = useQuery({ queryKey: [M, "sellers", "payable"], enabled: on, queryFn: async ({ signal }) => (await adminApi.marketplaceSellersList({ page_size: 100 }, { signal })).data });
  const [seller, setSeller] = useState("");
  const [amount, setAmount] = useState("");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const create = useMutation({
    mutationFn: async () => (await adminApi.marketplacePayoutsCreate({ seller, amount, reference, note })).data,
    onSuccess: () => { setAmount(""); setReference(""); setNote(""); void qc.invalidateQueries({ queryKey: [M] }); },
  });
  const payable = (sellers.data?.results ?? []).filter((s) => Number(s.balance.available) > 0 || Number(s.balance.held) > 0);
  const chosen = payable.find((s) => s.id === seller);
  return (
    <div className="grid gap-6">
      <MarketplaceNav />
      <PageHeader title="Payouts" description="Record bank transfers you have made to sellers. Earnings become available once the return window has passed." />
      {active.data && !on ? <OffNotice /> : null}
      {on && can(me.permissions, "marketplace.payout.create") ? (
        <Card>
          <CardHeader><CardTitle className="text-base">Record a payout</CardTitle></CardHeader>
          <CardContent>
            {create.error ? <Alert variant="destructive">{errText(create.error)}</Alert> : null}
            {create.isSuccess ? <Alert variant="success">Payout of {money(create.data.amount)} to {create.data.seller_name} recorded.</Alert> : null}
            <form className="mt-2 grid max-w-md gap-4" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
              <Field label="Seller" htmlFor="po-seller" hint={chosen ? `Available ${money(chosen.balance.available)} · held ${money(chosen.balance.held)} · bank ${chosen.bank_ifsc} ${chosen.bank_account}` : undefined}>
                <Select id="po-seller" value={seller} onChange={(e) => setSeller(e.target.value)}>
                  <option value="">Choose…</option>
                  {payable.map((s) => <option key={s.id} value={s.id}>{s.display_name} ({money(s.balance.available)} available)</option>)}
                </Select>
              </Field>
              <FormField label="Amount (₹)" name="po-amount" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
              <FormField label="Bank reference (UTR)" name="po-ref" value={reference} onChange={(e) => setReference(e.target.value)} />
              <FormField label="Note (optional)" name="po-note" value={note} onChange={(e) => setNote(e.target.value)} />
              <div><Button type="submit" disabled={create.isPending || !seller || !amount || !reference}>Record payout</Button></div>
            </form>
          </CardContent>
        </Card>
      ) : null}
      {on && payouts.data ? (
        payouts.data.results.length ? (
          <Table aria-label="Payouts">
            <THead><tr><TH>Date</TH><TH>Seller</TH><TH>Reference</TH><TH className="text-right">Amount</TH></tr></THead>
            <tbody>
              {payouts.data.results.map((p) => (
                <tr key={p.id}><TD className="text-xs">{formatDateTime(p.created_at)}</TD><TD>{p.seller_name}</TD><TD>{p.reference}{p.note ? <span className="block text-xs text-muted-foreground">{p.note}</span> : null}</TD><TD className="text-right">{money(p.amount)}</TD></tr>
              ))}
            </tbody>
          </Table>
        ) : <EmptyState>No payouts yet.</EmptyState>
      ) : null}
      <Pager page={page} count={payouts.data?.count ?? 0} onPage={setPage} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Seller orders
// ---------------------------------------------------------------------------
const SO_TONE: Record<string, "neutral" | "success" | "warning" | "danger" | "info"> = {
  awaiting_payment: "warning", pending: "warning", accepted: "info", packed: "info", dispatched: "info", delivered: "success", rejected: "danger", cancelled: "neutral",
};

export function SellerOrdersScreen() {
  const active = useActive();
  const on = active.data?.enabled === true;
  const [page, setPage] = useState(1);
  const orders = useQuery({ queryKey: [M, "orders", page], enabled: on, queryFn: async ({ signal }) => (await adminApi.marketplaceSellerOrdersList({ page }, { signal })).data, placeholderData: (p) => p });
  const rows = orders.data?.results ?? [];
  return (
    <div className="grid gap-6">
      <MarketplaceNav />
      <PageHeader title="Seller orders" description="Each order is split per seller. Sellers accept, pack and dispatch their own part." />
      {active.data && !on ? <OffNotice /> : null}
      {on && orders.data && rows.length === 0 ? <EmptyState>No seller orders yet.</EmptyState> : null}
      {rows.length ? (
        <Table>
          <THead><tr><TH>Number</TH><TH>Seller</TH><TH>Status</TH><TH>Tracking</TH><TH className="text-right">Sale</TH><TH className="text-right">Commission</TH><TH className="text-right">Seller earns</TH></tr></THead>
          <tbody>
            {rows.map((o) => (
              <tr key={o.id}>
                <TD>{o.number}<span className="block text-xs text-muted-foreground">{formatDateTime(o.created_at)}</span></TD>
                <TD>{o.seller_name}</TD>
                <TD><Badge tone={SO_TONE[o.status] ?? "neutral"}>{o.status.replace(/_/g, " ")}</Badge>{o.reject_reason ? <span className="block text-xs text-muted-foreground">{o.reject_reason}</span> : null}</TD>
                <TD className="text-xs">{o.tracking ? [o.tracking.carrier, o.tracking.number].filter(Boolean).join(" · ") : "—"}</TD>
                <TD className="text-right">{money(o.subtotal)}</TD>
                <TD className="text-right">{money(o.commission_total)}</TD>
                <TD className="text-right">{money(o.earning_total)}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
      <Pager page={page} count={orders.data?.count ?? 0} onPage={setPage} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Shipping zones (Orders > Shipping zones; works with or without the marketplace)
// ---------------------------------------------------------------------------
const Z = "/api/v1/admin/settings/shipping-zones";
const split = (v: string) => v.split(",").map((x) => x.trim()).filter(Boolean);

export function ShippingZonesScreen() {
  const qc = useQueryClient();
  const zones = useQuery({ queryKey: [Z], queryFn: async ({ signal }) => (await adminApi.settingsShippingZonesList({ signal })).data });
  const blank = { id: "", name: "", pins: "", states: "", rate: "", free: "" };
  const [form, setForm] = useState(blank);
  const save = useMutation({
    mutationFn: async () => {
      const body = { name: form.name, pin_prefixes: split(form.pins), states: split(form.states), rate: form.rate, free_above: form.free || null };
      return form.id ? (await adminApi.settingsShippingZonesPartialUpdate(form.id, body)).data : (await adminApi.settingsShippingZonesCreate(body)).data;
    },
    onSuccess: () => { setForm(blank); void qc.invalidateQueries({ queryKey: [Z] }); },
  });
  const remove = useMutation({ mutationFn: async (id: string) => adminApi.settingsShippingZonesDestroy(id), onSuccess: () => void qc.invalidateQueries({ queryKey: [Z] }) });
  return (
    <div className="grid gap-6">
      <OrdersNav />
      <PageHeader title="Shipping zones" description="Charge different shipping by PIN code or state. The longest matching PIN prefix wins, then the state; other addresses use the flat rate under Payments & shipping." />
      {save.error ?? remove.error ? <Alert variant="destructive">{errText(save.error ?? remove.error)}</Alert> : null}
      {zones.data ? (
        zones.data.length ? (
          <Table aria-label="Shipping zones">
            <THead><tr><TH>Zone</TH><TH>PIN prefixes</TH><TH>States</TH><TH className="text-right">Rate</TH><TH className="text-right">Free above</TH><TH><span className="sr-only">Actions</span></TH></tr></THead>
            <tbody>
              {zones.data.map((z) => {
                const pins = (z.pin_prefixes as string[] | undefined) ?? [];
                const states = (z.states as string[] | undefined) ?? [];
                return (
                  <tr key={z.id}>
                    <TD className="font-medium">{z.name}</TD><TD className="text-xs">{pins.join(", ") || "—"}</TD><TD className="text-xs">{states.join(", ") || "—"}</TD>
                    <TD className="text-right">{money(z.rate)}</TD><TD className="text-right">{z.free_above ? money(z.free_above) : "—"}</TD>
                    <TD className="text-right">
                      <Button size="sm" variant="outline" onClick={() => setForm({ id: z.id, name: z.name, pins: pins.join(", "), states: states.join(", "), rate: z.rate, free: z.free_above ?? "" })}>Edit</Button>{" "}
                      <Button size="sm" variant="outline" onClick={() => { if (window.confirm(`Delete ${z.name}?`)) remove.mutate(z.id); }}>Delete</Button>
                    </TD>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        ) : <EmptyState>No zones: every order pays the flat shipping fee.</EmptyState>
      ) : null}
      <Card>
        <CardHeader><CardTitle className="text-base">{form.id ? `Edit ${form.name}` : "Add a zone"}</CardTitle></CardHeader>
        <CardContent>
          <form className="grid max-w-md gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
            <FormField label="Name" name="zone-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            <FormField label="PIN code prefixes (comma separated)" name="zone-pins" placeholder="560, 5601" value={form.pins} onChange={(e) => setForm({ ...form, pins: e.target.value })} />
            <FormField label="States (comma separated)" name="zone-states" placeholder="Karnataka, Kerala" value={form.states} onChange={(e) => setForm({ ...form, states: e.target.value })} />
            <FormField label="Shipping rate (₹)" name="zone-rate" inputMode="decimal" value={form.rate} onChange={(e) => setForm({ ...form, rate: e.target.value })} />
            <FormField label="Free shipping above (₹, optional)" name="zone-free" inputMode="decimal" value={form.free} onChange={(e) => setForm({ ...form, free: e.target.value })} />
            <div className="flex gap-2">
              <Button type="submit" disabled={save.isPending || !form.name || !form.rate}>{form.id ? "Save zone" : "Add zone"}</Button>
              {form.id ? <Button type="button" variant="outline" onClick={() => setForm(blank)}>Cancel</Button> : null}
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
