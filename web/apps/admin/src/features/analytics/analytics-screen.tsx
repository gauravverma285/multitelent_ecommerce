"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, FormField, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { useSession } from "@/features/auth/require-session";

const money = (v: string | number | null | undefined) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(Number(v ?? 0));
const money2 = (v: string | number | null | undefined) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(v ?? 0));
/** Shift a YYYY-MM-DD date by whole days (calendar arithmetic, no timezone involved). */
const shiftDate = (ymd: string, days: number) => {
  const t = new Date(`${ymd}T00:00:00Z`);
  t.setUTCDate(t.getUTCDate() + days);
  return t.toISOString().slice(0, 10);
};
const LABEL: Record<string, string> = { online: "Online store", pos: "Point of sale", razorpay: "Online (Razorpay)", cod: "Cash on delivery", cash: "Cash (in store)", upi: "UPI (in store)", card: "Card (in store)" };

/* Reference palette (dataviz skill): categorical slot 1, recessive grid / baseline, text inks. */
const VIZ = { series: "#257de0", grid: "#e7e7e7", baseline: "#c2c2c2", ink: "#191919", ink2: "#666666" };

function periodLabel(p: string, interval: string) {
  const d = new Date(`${p}T00:00:00`);
  if (interval === "month") return d.toLocaleDateString("en-IN", { month: "short", year: "2-digit" });
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

/** Single-series column chart: net sales per period. One y-axis, hover + keyboard tooltip. */
function SalesChart({ series, interval }: { series: adminApi.SeriesPoint[]; interval: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 720, H = 240, padL = 56, padB = 28, padT = 12;
  const max = Math.max(1, ...series.map((p) => Number(p.net)));
  const step = Math.pow(10, Math.floor(Math.log10(max)));
  const top = Math.ceil(max / step) * step;
  const ticks = [0, top / 2, top];
  const band = (W - padL) / Math.max(1, series.length);
  const barW = Math.min(24, Math.max(2, band - 2)); // <= 24px, 2px air between adjacent bars
  const y = (v: number) => padT + (H - padT - padB) * (1 - v / top);
  const every = Math.ceil(series.length / 8); // selective axis labels
  const h = hover !== null ? series[hover] : null;
  return (
    <figure className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`Net sales by ${interval}`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={padL} x2={W} y1={y(t)} y2={y(t)} stroke={t === 0 ? VIZ.baseline : VIZ.grid} strokeWidth={1} />
            <text x={padL - 6} y={y(t) + 4} textAnchor="end" fontSize={11} fill={VIZ.ink2}>{money(t)}</text>
          </g>
        ))}
        {series.map((p, i) => {
          const v = Number(p.net);
          const x = padL + i * band + (band - barW) / 2;
          const top0 = y(v), base = y(0), r = Math.min(4, (base - top0) / 2);
          return (
            <g key={p.period} tabIndex={0} role="graphics-symbol" aria-label={`${periodLabel(p.period, interval)}: ${money2(p.net)}, ${p.orders} orders`}
              onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(i)} onBlur={() => setHover(null)}
              className="outline-none">
              {/* Hit target taller and wider than the mark */}
              <rect x={padL + i * band} y={padT} width={band} height={H - padT - padB} fill="transparent" />
              {v > 0 ? (
                <path d={`M${x},${base} V${top0 + r} Q${x},${top0} ${x + r},${top0} H${x + barW - r} Q${x + barW},${top0} ${x + barW},${top0 + r} V${base} Z`}
                  fill={VIZ.series} opacity={hover === null || hover === i ? 1 : 0.55} />
              ) : null}
              {i % every === 0 ? <text x={padL + i * band + band / 2} y={H - 8} textAnchor="middle" fontSize={11} fill={VIZ.ink2}>{periodLabel(p.period, interval)}</text> : null}
            </g>
          );
        })}
      </svg>
      {h ? (
        <div role="status" className="pointer-events-none absolute right-2 top-2 rounded-md border border-border bg-background px-3 py-2 text-xs shadow-sm">
          <p className="font-medium" style={{ color: VIZ.ink }}>{periodLabel(h.period, interval)}</p>
          <p style={{ color: VIZ.ink2 }}>{money2(h.net)} · {h.orders} order{h.orders === 1 ? "" : "s"}</p>
          {Number(h.discounts) ? <p style={{ color: VIZ.ink2 }}>Discounts {money2(h.discounts)}</p> : null}
        </div>
      ) : null}
    </figure>
  );
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg border border-border p-4">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
      {sub ? <p className="mt-1 text-xs text-muted-foreground">{sub}</p> : null}
    </div>
  );
}

export function AnalyticsScreen() {
  const { me } = useSession();
  // Empty = let the server pick the last 30 days in the STORE's timezone (the browser's date
  // can be a day off, e.g. a UTC machine viewing an Indian store after 18:30 UTC).
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [interval, setInterval] = useState<"day" | "week" | "month">("day");
  const params = { ...(from ? { from } : {}), ...(to ? { to } : {}), interval };
  const report = useQuery({ queryKey: ["/api/v1/admin/analytics/sales", params], queryFn: async ({ signal }) => (await adminApi.analyticsSalesRetrieve(params, { signal })).data, placeholderData: (p) => p });
  const d = report.data;
  const [showTable, setShowTable] = useState(false);
  const canExport = me.permissions.includes("analytics.report.export");
  const exportHref = (r: string) => `/api/v1/admin/analytics/export?report=${r}&from=${from || (d?.from ?? "")}&to=${to || (d?.to ?? "")}&interval=${interval}`;
  const err = report.error instanceof ApiError ? Object.values(report.error.fields)[0]?.join(" ") ?? report.error.message : null;
  const presets = useMemo(() => [["Last 7 days", 6], ["Last 30 days", 29], ["Last 90 days", 89]] as const, []);
  const s = d?.summary;
  return (
    <div className="grid gap-6">
      <PageHeader title="Analytics" description={`Sales in your store's timezone${d ? ` (${d.timezone})` : ""}. Online orders count once confirmed; point-of-sale sales immediately. Cancelled orders are excluded.`} />
      <div className="flex flex-wrap items-end gap-3" role="group" aria-label="Date range">
        {presets.map(([label, days]) => (
          <Button key={label} size="sm" variant="outline" disabled={!d} onClick={() => { const end = to || d!.to; setTo(end); setFrom(shiftDate(end, -days)); }}>{label}</Button>
        ))}
        <FormField label="From" name="from" type="date" value={from || (d?.from ?? "")} onChange={(e) => setFrom(e.target.value)} />
        <FormField label="To" name="to" type="date" value={to || (d?.to ?? "")} onChange={(e) => setTo(e.target.value)} />
        <label className="grid gap-1 text-sm">
          <span>Group by</span>
          <Select aria-label="Group by" value={interval} onChange={(e) => setInterval(e.target.value as typeof interval)}>
            <option value="day">Day</option><option value="week">Week</option><option value="month">Month</option>
          </Select>
        </label>
      </div>
      {err ? <Alert variant="destructive">{err}</Alert> : null}
      {s ? (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Tile label="Net sales" value={money(s.net)} sub={`${money(s.gross)} gross · ${money(s.shipping)} shipping`} />
            <Tile label="Orders" value={String(s.orders)} sub={`${s.units} items`} />
            <Tile label="Average order" value={money(s.average_order_value)} />
            <Tile label="Customers" value={String(s.customers_new + s.customers_returning)} sub={`${s.customers_new} new · ${s.customers_returning} returning · ${s.guest_or_walk_in_orders} walk-in`} />
            <Tile label="Discounts" value={money(s.discounts)} />
            <Tile label="Refunded" value={money(s.refunds)} />
            {Number(s.tax) ? <Tile label="GST collected" value={money(s.tax)} sub="Included in net sales" /> : null}
          </div>
          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle className="text-base">Net sales by {interval}</CardTitle>
              <div className="flex gap-2">
                <Button size="sm" variant="outline" aria-pressed={showTable} onClick={() => setShowTable((v) => !v)}>{showTable ? "Show chart" : "Show table"}</Button>
                {canExport ? <a className="inline-flex h-8 items-center rounded-md border border-border px-3 text-sm" href={exportHref("series")}>CSV</a> : null}
              </div>
            </CardHeader>
            <CardContent>
              {d.series.every((p) => !p.orders) ? <EmptyState>No sales in this period.</EmptyState> : showTable ? (
                <Table aria-label={`Net sales by ${interval}`}>
                  <THead><tr><TH>Period</TH><TH className="text-right">Orders</TH><TH className="text-right">Net sales</TH><TH className="text-right">Discounts</TH><TH className="text-right">Refunded</TH></tr></THead>
                  <tbody>{d.series.map((p) => <tr key={p.period}><TD>{periodLabel(p.period, interval)}</TD><TD className="text-right">{p.orders}</TD><TD className="text-right">{money2(p.net)}</TD><TD className="text-right">{money2(p.discounts)}</TD><TD className="text-right">{money2(p.refunds)}</TD></tr>)}</tbody>
                </Table>
              ) : <SalesChart series={d.series} interval={interval} />}
            </CardContent>
          </Card>
          <div className="grid gap-6 lg:grid-cols-2">
            <Ranked title="Top products" csv={canExport ? exportHref("products") : null} rows={d.top_products.map((p) => [p.product_name, `${p.units} sold`, money2(p.sales)])} />
            <Ranked title="Top categories" csv={canExport ? exportHref("categories") : null} rows={d.top_categories.map((c) => [c.category, `${c.units} sold`, money2(c.sales)])} />
            <Ranked title="Sales channels" rows={d.channels.map((c) => [LABEL[c.channel] ?? c.channel, `${c.orders} orders`, money2(c.net)])} />
            <Ranked title="Payment methods" rows={d.payment_methods.map((p) => [LABEL[p.payment_method] ?? p.payment_method, `${p.orders} orders`, money2(p.net)])} />
            <Ranked title="Coupons" csv={canExport ? exportHref("coupons") : null} rows={d.coupons.map((c) => [c.name, `${c.orders} orders`, `${money2(c.discount)} off`])} />
            {d.gst.length ? (
              <Card>
                <CardHeader className="flex-row items-center justify-between">
                  <CardTitle className="text-base">GST summary</CardTitle>
                  {canExport ? <a className="text-sm underline" href={exportHref("gst")}>CSV</a> : null}
                </CardHeader>
                <CardContent>
                  <Table aria-label="GST summary">
                    <THead><tr><TH>Rate</TH><TH>Supply</TH><TH className="text-right">Taxable</TH><TH className="text-right">CGST</TH><TH className="text-right">SGST</TH><TH className="text-right">IGST</TH></tr></THead>
                    <tbody>{d.gst.map((g) => (
                      <tr key={`${g.rate}-${g.supply}`}>
                        <TD>{Number(g.rate)}%</TD><TD>{g.supply === "intra" ? "Within state" : "Other states"}</TD>
                        <TD className="text-right tabular-nums">{money2(g.taxable)}</TD><TD className="text-right tabular-nums">{money2(g.cgst)}</TD>
                        <TD className="text-right tabular-nums">{money2(g.sgst)}</TD><TD className="text-right tabular-nums">{money2(g.igst)}</TD>
                      </tr>
                    ))}</tbody>
                  </Table>
                </CardContent>
              </Card>
            ) : null}
            {canExport ? (
              <Card><CardHeader><CardTitle className="text-base">Order export</CardTitle></CardHeader>
                <CardContent className="text-sm">Every sale in the range with its totals. <a className="underline" href={exportHref("orders")}>Download CSV</a></CardContent></Card>
            ) : null}
          </div>
        </>
      ) : report.isPending ? <p className="text-sm text-muted-foreground">Loading…</p> : null}
    </div>
  );
}

function Ranked({ title, rows, csv }: { title: string; rows: string[][]; csv?: string | null }) {
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="text-base">{title}</CardTitle>
        {csv ? <a className="text-sm underline" href={csv}>CSV</a> : null}
      </CardHeader>
      <CardContent>
        {rows.length ? (
          <Table aria-label={title}>
            <tbody>{rows.map((r, i) => <tr key={`${r[0]}-${i}`}><TD>{r[0]}</TD><TD className="text-right text-xs text-muted-foreground">{r[1]}</TD><TD className="text-right tabular-nums">{r[2]}</TD></tr>)}</tbody>
          </Table>
        ) : <p className="text-sm text-muted-foreground">Nothing yet.</p>}
      </CardContent>
    </Card>
  );
}
