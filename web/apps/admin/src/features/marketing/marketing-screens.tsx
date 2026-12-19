"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead, cn } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

const K = "/api/v1/admin/marketing/coupons";
const can = (perms: readonly string[], p: string) => perms.includes(p);
const money = (v: string | number | null | undefined) =>
  v === null || v === undefined || v === "" ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(v));

function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

const STATUS_TONE: Record<string, "neutral" | "success" | "warning" | "danger" | "info"> = {
  active: "success", scheduled: "info", paused: "neutral", expired: "neutral", used_up: "warning",
};
const KIND_LABEL: Record<string, string> = {
  percentage: "% off", fixed: "Amount off", free_shipping: "Free shipping", buy_x_get_y: "Buy X get Y",
};

export function describe(c: Pick<adminApi.Coupon, "kind" | "value" | "buy_quantity" | "get_quantity" | "applies_to">): string {
  const v = Number(c.value ?? 0);
  const what = c.kind === "percentage" ? `${v}% off` : c.kind === "fixed" ? `${money(v)} off` : c.kind === "free_shipping" ? "Free shipping"
    : `Buy ${c.buy_quantity} get ${c.get_quantity}${v === 100 ? " free" : ` at ${v}% off`}`;
  return c.applies_to && c.applies_to !== "all" ? `${what} on selected ${c.applies_to}` : what;
}

export function MarketingNav() {
  const { me } = useSession();
  const path = usePathname();
  const tabs = [
    { href: "/marketing", label: "Coupons & promotions", p: "marketing.coupon.view", exact: false, module: "" },
    { href: "/marketing/loyalty", label: "Loyalty points", p: "loyalty.points.view", exact: true, module: "loyalty" },
    { href: "/marketing/gift-cards", label: "Gift cards", p: "gift_cards.card.view", exact: true, module: "gift_cards" },
    { href: "/marketing/referrals", label: "Referrals", p: "referrals.referral.view", exact: true, module: "referrals" },
    { href: "/marketing/audience", label: "Audience", p: "campaigns.audience.view", exact: true, module: "campaigns" },
    { href: "/marketing/campaigns", label: "Email campaigns", p: "campaigns.campaign.view", exact: true, module: "campaigns" },
    { href: "/marketing/settings", label: "Cart reminders", p: "marketing.settings.manage_settings", exact: true, module: "" },
  ];
  // Each exact tab owns its path and the pages under it; the coupons tab has the rest.
  const own = tabs.filter((t) => t.exact).map((t) => t.href);
  const under = (href: string) => path === href || path.startsWith(`${href}/`);
  return (
    <nav aria-label="Marketing" className="flex flex-wrap gap-1 border-b border-border">
      {tabs.filter((t) => can(me.permissions, t.p) && (!t.module || me.modules.includes(t.module))).map((t) => {
        const active = t.exact ? under(t.href) : path.startsWith(t.href) && !own.some(under);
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

export function CouponsScreen() {
  const { me } = useSession();
  const [type, setType] = useState("");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const params = { type: type || undefined, q: search || undefined, page };
  const coupons = useQuery({ queryKey: [K, params], queryFn: async ({ signal }) => (await adminApi.marketingCouponsList(params, { signal })).data, placeholderData: (p) => p });
  const rows = coupons.data?.results ?? [];
  const pages = Math.max(1, Math.ceil((coupons.data?.count ?? 0) / 25));
  return (
    <div className="grid gap-6">
      <MarketingNav />
      <PageHeader
        title="Coupons & promotions"
        description="Codes shoppers enter at checkout, and automatic promotions (flash sales) applied without a code. One offer applies per order: an entered code, otherwise the best automatic one."
        actions={can(me.permissions, "marketing.coupon.create") ? <Link href="/marketing/new" className="inline-flex h-9 items-center rounded-md bg-primary px-3 text-sm font-medium text-primary-foreground">New coupon</Link> : null}
      />
      <div className="flex flex-wrap gap-2">
        <form role="search" className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setSearch(q.trim()); setPage(1); }}>
          <Input aria-label="Search coupons" placeholder="Code or name" className="w-64" value={q} onChange={(e) => setQ(e.target.value)} />
          <Button type="submit" variant="outline">Search</Button>
        </form>
        <Select aria-label="Type" className="w-48" value={type} onChange={(e) => { setType(e.target.value); setPage(1); }}>
          <option value="">All</option>
          <option value="code">Codes</option>
          <option value="automatic">Automatic promotions</option>
        </Select>
      </div>
      {coupons.data && rows.length === 0 ? <EmptyState>No coupons yet.</EmptyState> : null}
      {rows.length ? (
        <Table>
          <THead><tr><TH>Code / name</TH><TH>Offer</TH><TH>Status</TH><TH>Ends</TH><TH className="text-right">Used</TH><TH className="text-right">Discount given</TH></tr></THead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.id}>
                <TD><Link className="font-medium hover:underline" href={`/marketing/${c.id}`}>{c.code || c.name}</Link>{c.code ? <span className="block text-xs text-muted-foreground">{c.name}</span> : <span className="block text-xs text-muted-foreground">Automatic{c.show_badge ? " · sale badge" : ""}</span>}</TD>
                <TD className="text-xs">{describe(c)}</TD>
                <TD><Badge tone={STATUS_TONE[c.status] ?? "neutral"}>{c.status.replace("_", " ")}</Badge></TD>
                <TD className="whitespace-nowrap text-xs">{c.ends_at ? formatDateTime(c.ends_at) : "—"}</TD>
                <TD className="text-right">{c.times_used}{c.usage_limit ? ` / ${c.usage_limit}` : ""}</TD>
                <TD className="text-right">{money(c.discount_given)}</TD>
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

type FormState = {
  name: string; code: string; description: string; auto: boolean; badge: boolean; active: boolean;
  kind: string; value: string; buy: string; get: string;
  applies: string; categories: string[]; products: { id: string; name: string }[];
  emails: string; firstOrder: boolean; min: string; max: string; limit: string; perCustomer: string;
  starts: string; ends: string;
};

/** datetime-local (browser local time) <-> ISO with offset. */
const toLocal = (iso: string | null | undefined) => {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
const toIso = (local: string) => (local ? new Date(local).toISOString() : null);

function initial(c?: adminApi.Coupon): FormState {
  return {
    name: c?.name ?? "", code: c?.code ?? "", description: c?.description ?? "", auto: c?.auto_apply ?? false,
    badge: c?.show_badge ?? false, active: c?.is_active ?? true, kind: c?.kind ?? "percentage", value: c?.value ?? "",
    buy: String(c?.buy_quantity ?? "2"), get: String(c?.get_quantity ?? "1"), applies: c?.applies_to ?? "all",
    categories: (c?.category_ids as string[] | undefined) ?? [], products: ((c?.product_ids as string[] | undefined) ?? []).map((id) => ({ id, name: id })),
    emails: (c?.customer_emails ?? []).join(", "), firstOrder: c?.first_order_only ?? false,
    min: c?.min_subtotal ?? "", max: c?.max_discount ?? "", limit: c?.usage_limit ? String(c.usage_limit) : "",
    perCustomer: c?.per_customer_limit ? String(c.per_customer_limit) : "", starts: toLocal(c?.starts_at), ends: toLocal(c?.ends_at),
  };
}

export function CouponEditScreen({ id }: { id?: string }) {
  const { me } = useSession();
  const qc = useQueryClient();
  const router = useRouter();
  const existing = useQuery({ queryKey: [K, id], enabled: !!id, queryFn: async ({ signal }) => (await adminApi.marketingCouponsRetrieve(id!, { signal })).data });
  if (id && existing.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (id && existing.isError) return <Alert variant="destructive">{existing.error.message}</Alert>;
  return <CouponForm key={existing.data?.id ?? "new"} coupon={existing.data} canEdit={can(me.permissions, id ? "marketing.coupon.edit" : "marketing.coupon.create")}
    canDelete={can(me.permissions, "marketing.coupon.delete")}
    onSaved={(c) => { void qc.invalidateQueries({ queryKey: [K] }); if (!id) router.push(`/marketing/${c.id}`); }}
    onDeleted={() => { void qc.invalidateQueries({ queryKey: [K] }); router.push("/marketing"); }} />;
}

function CouponForm({ coupon, canEdit, canDelete, onSaved, onDeleted }: {
  coupon?: adminApi.Coupon; canEdit: boolean; canDelete: boolean; onSaved: (c: adminApi.Coupon) => void; onDeleted: () => void;
}) {
  const [f, setF] = useState<FormState>(() => initial(coupon));
  const set = <T extends keyof FormState>(k: T, v: FormState[T]) => setF((s) => ({ ...s, [k]: v }));
  const cats = useQuery({ queryKey: ["/api/v1/admin/catalog/categories"], queryFn: async ({ signal }) => (await adminApi.catalogCategoriesList({ signal })).data });
  const [pq, setPq] = useState("");
  const found = useQuery({ queryKey: ["/api/v1/admin/catalog/products", { q: pq }], enabled: pq.length > 1, queryFn: async ({ signal }) => (await adminApi.catalogProductsList({ q: pq }, { signal })).data });
  const save = useMutation({
    mutationFn: async () => {
      const body: adminApi.CouponWriteRequest = {
        name: f.name, code: f.auto ? f.code : f.code, description: f.description, auto_apply: f.auto, show_badge: f.auto && f.badge,
        is_active: f.active, kind: f.kind as adminApi.CouponKindEnum, value: f.kind === "free_shipping" ? "0" : f.value || "0",
        buy_quantity: f.kind === "buy_x_get_y" ? Number(f.buy) || null : null, get_quantity: f.kind === "buy_x_get_y" ? Number(f.get) || null : null,
        applies_to: f.applies as adminApi.CouponAppliesToEnum, category_ids: f.applies === "categories" ? f.categories : [],
        product_ids: f.applies === "products" ? f.products.map((p) => p.id) : [],
        customer_emails: f.emails.split(/[\s,;]+/).map((e) => e.trim()).filter(Boolean), first_order_only: f.firstOrder,
        min_subtotal: f.min || null, max_discount: f.max || null, usage_limit: f.limit ? Number(f.limit) : null,
        per_customer_limit: f.perCustomer ? Number(f.perCustomer) : null, starts_at: toIso(f.starts), ends_at: toIso(f.ends),
      };
      return coupon ? (await adminApi.marketingCouponsPartialUpdate(coupon.id, body)).data : (await adminApi.marketingCouponsCreate(body)).data;
    },
    onSuccess: onSaved,
  });
  const remove = useMutation({ mutationFn: async () => adminApi.marketingCouponsDestroy(coupon!.id), onSuccess: onDeleted });
  const uses = useQuery({ queryKey: [K, coupon?.id, "uses"], enabled: !!coupon, queryFn: async ({ signal }) => (await adminApi.marketingCouponsRedemptionsList(coupon!.id, { signal })).data });
  const errors = fieldErrors(save.error);
  const general = save.error && !Object.keys(errors).length ? (save.error as Error).message : null;
  return (
    <div className="grid gap-6">
      <MarketingNav />
      <div>
        <Link href="/marketing" className="text-sm text-muted-foreground underline">← Coupons</Link>
        <PageHeader title={coupon ? coupon.code || coupon.name : "New coupon"} description={coupon ? `${describe(coupon)} · used ${coupon.times_used} time${coupon.times_used === 1 ? "" : "s"}` : "Discounts are always calculated by the server from the live cart."} />
      </div>
      {general ? <Alert variant="destructive">{general}</Alert> : null}
      {Object.keys(errors).length ? <Alert variant="destructive">Please fix the highlighted fields.</Alert> : null}
      {save.isSuccess && coupon ? <Alert variant="success">Saved.</Alert> : null}
      <form className="grid max-w-2xl gap-6" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        <Card>
          <CardHeader><CardTitle className="text-base">Offer</CardTitle></CardHeader>
          <CardContent className="grid gap-4">
            <FormField label="Name (shown to shoppers)" name="c-name" value={f.name} onChange={(e) => set("name", e.target.value)} error={errors.name} />
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={f.auto} onChange={(e) => set("auto", e.target.checked)} />
              Automatic promotion (applied without a code, e.g. a flash sale)
            </label>
            <FormField label={f.auto ? "Code (optional)" : "Code"} name="c-code" className="uppercase" value={f.code} onChange={(e) => set("code", e.target.value)} error={errors.code} />
            {f.auto ? (
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={f.badge} onChange={(e) => set("badge", e.target.checked)} />
                Show a sale badge on matching products
              </label>
            ) : null}
            <FormField label="Description (optional)" name="c-desc" value={f.description} onChange={(e) => set("description", e.target.value)} error={errors.description} />
            <Field label="Type" htmlFor="c-kind" error={errors.kind}>
              <Select id="c-kind" value={f.kind} onChange={(e) => set("kind", e.target.value)}>
                {Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </Select>
            </Field>
            {f.kind === "percentage" ? <FormField label="Discount (%)" name="c-value" inputMode="decimal" value={f.value} onChange={(e) => set("value", e.target.value)} error={errors.value} /> : null}
            {f.kind === "fixed" ? <FormField label="Discount (₹)" name="c-value" inputMode="decimal" value={f.value} onChange={(e) => set("value", e.target.value)} error={errors.value} /> : null}
            {f.kind === "buy_x_get_y" ? (
              <div className="grid grid-cols-3 gap-3">
                <FormField label="Buy" name="c-buy" inputMode="numeric" value={f.buy} onChange={(e) => set("buy", e.target.value)} error={errors.buy_quantity} />
                <FormField label="Get" name="c-get" inputMode="numeric" value={f.get} onChange={(e) => set("get", e.target.value)} error={errors.get_quantity} />
                <FormField label="Get at (% off)" name="c-value" inputMode="decimal" placeholder="100" value={f.value} onChange={(e) => set("value", e.target.value)} error={errors.value} />
              </div>
            ) : null}
            <Field label="Applies to" htmlFor="c-applies" error={errors.applies_to}>
              <Select id="c-applies" value={f.applies} onChange={(e) => set("applies", e.target.value)}>
                <option value="all">Whole cart</option>
                <option value="categories">Categories</option>
                <option value="products">Products</option>
              </Select>
            </Field>
            {f.applies === "categories" ? (
              <fieldset className="grid gap-1 text-sm">
                <legend className="mb-1 font-medium">Categories</legend>
                {(cats.data ?? []).map((c) => (
                  <label key={c.id} className="flex items-center gap-2">
                    <input type="checkbox" checked={f.categories.includes(c.id)} onChange={(e) => set("categories", e.target.checked ? [...f.categories, c.id] : f.categories.filter((x) => x !== c.id))} />
                    {c.name}
                  </label>
                ))}
                {errors.category_ids ? <p className="text-red-700">{errors.category_ids}</p> : null}
              </fieldset>
            ) : null}
            {f.applies === "products" ? (
              <div className="grid gap-2 text-sm">
                <FormField label="Find products" name="c-pq" value={pq} onChange={(e) => setPq(e.target.value)} placeholder="Name or SKU" />
                <ul className="grid gap-1">
                  {(found.data?.results ?? []).filter((p) => !f.products.some((x) => x.id === p.id)).slice(0, 8).map((p) => (
                    <li key={p.id}><button type="button" className="underline" onClick={() => set("products", [...f.products, { id: p.id, name: p.name }])}>Add {p.name}</button></li>
                  ))}
                </ul>
                <p className="font-medium">Selected ({f.products.length})</p>
                <ul className="grid gap-1">
                  {f.products.map((p) => <li key={p.id} className="flex gap-2"><span>{p.name === p.id ? "Product" : p.name}</span><button type="button" className="underline" onClick={() => set("products", f.products.filter((x) => x.id !== p.id))}>Remove</button></li>)}
                </ul>
                {errors.product_ids ? <p className="text-red-700">{errors.product_ids}</p> : null}
              </div>
            ) : null}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle className="text-base">Conditions and limits</CardTitle></CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <FormField label="Minimum cart amount (₹)" name="c-min" inputMode="decimal" value={f.min} onChange={(e) => set("min", e.target.value)} error={errors.min_subtotal} />
            <FormField label="Maximum discount (₹)" name="c-max" inputMode="decimal" value={f.max} onChange={(e) => set("max", e.target.value)} error={errors.max_discount} />
            <FormField label="Total uses (blank = unlimited)" name="c-limit" inputMode="numeric" value={f.limit} onChange={(e) => set("limit", e.target.value)} error={errors.usage_limit} />
            <FormField label="Uses per customer" name="c-per" inputMode="numeric" value={f.perCustomer} onChange={(e) => set("perCustomer", e.target.value)} error={errors.per_customer_limit} />
            <FormField label="Starts" name="c-starts" type="datetime-local" value={f.starts} onChange={(e) => set("starts", e.target.value)} error={errors.starts_at} />
            <FormField label="Ends" name="c-ends" type="datetime-local" value={f.ends} onChange={(e) => set("ends", e.target.value)} error={errors.ends_at} />
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input type="checkbox" checked={f.firstOrder} onChange={(e) => set("firstOrder", e.target.checked)} />
              First order only
            </label>
            <div className="sm:col-span-2">
              <FormField label="Only for these customers (emails, optional)" name="c-emails" value={f.emails} onChange={(e) => set("emails", e.target.value)} error={errors.customer_emails} />
            </div>
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input type="checkbox" checked={f.active} onChange={(e) => set("active", e.target.checked)} />
              Active (untick to pause)
            </label>
          </CardContent>
        </Card>
        {canEdit ? (
          <div className="flex gap-2">
            <Button type="submit" disabled={save.isPending}>{coupon ? "Save coupon" : "Create coupon"}</Button>
            {coupon && canDelete && coupon.times_used === 0 ? (
              <Button type="button" variant="outline" disabled={remove.isPending} onClick={() => { if (window.confirm("Delete this coupon?")) remove.mutate(); }}>Delete</Button>
            ) : null}
          </div>
        ) : null}
        {remove.error ? <Alert variant="destructive">{(remove.error as Error).message}</Alert> : null}
      </form>
      {coupon ? (
        <Card className="max-w-2xl">
          <CardHeader><CardTitle className="text-base">Orders that used it</CardTitle></CardHeader>
          <CardContent>
            {uses.data?.length ? (
              <Table aria-label="Redemptions">
                <THead><tr><TH>Order</TH><TH>Customer</TH><TH>Date</TH><TH className="text-right">Discount</TH></tr></THead>
                <tbody>
                  {uses.data.map((u) => (
                    <tr key={u.id}><TD><Link className="underline" href={`/orders/${u.order_id}`}>{u.order_number}</Link></TD><TD className="text-xs">{u.customer_email}</TD><TD className="text-xs">{formatDateTime(u.created_at)}</TD><TD className="text-right">{money(Number(u.discount) + Number(u.shipping_discount ?? 0))}</TD></tr>
                  ))}
                </tbody>
              </Table>
            ) : <p className="text-sm text-muted-foreground">Not used yet.</p>}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

export function MarketingSettingsScreen() {
  const qc = useQueryClient();
  const key = ["/api/v1/admin/marketing/settings"];
  const s = useQuery({ queryKey: key, queryFn: async ({ signal }) => (await adminApi.marketingSettingsRetrieve({ signal })).data });
  const [hours, setHours] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async (body: adminApi.PatchedMarketingSettingsRequest) => (await adminApi.marketingSettingsPartialUpdate(body)).data,
    onSuccess: (d) => { qc.setQueryData(key, d); setHours(null); },
  });
  return (
    <div className="grid gap-6">
      <MarketingNav />
      <PageHeader title="Cart reminders" description="Email signed-in customers (with a verified email) once when their cart has been left idle. Every email has a one-click unsubscribe link." />
      {save.error ? <Alert variant="destructive">{(save.error as Error).message}</Alert> : null}
      {save.isSuccess ? <Alert variant="success">Saved.</Alert> : null}
      {s.data ? (
        <Card className="max-w-md">
          <CardContent className="grid gap-4 pt-6">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={s.data.abandoned_cart_enabled} onChange={(e) => save.mutate({ abandoned_cart_enabled: e.target.checked })} />
              Send cart reminders
            </label>
            <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate({ abandoned_cart_hours: Number(hours ?? s.data.abandoned_cart_hours) }); }}>
              <FormField label="Send after (hours idle)" name="hours" inputMode="numeric" value={hours ?? String(s.data.abandoned_cart_hours)} onChange={(e) => setHours(e.target.value)} />
              <Button type="submit" variant="outline" disabled={save.isPending}>Save</Button>
            </form>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
