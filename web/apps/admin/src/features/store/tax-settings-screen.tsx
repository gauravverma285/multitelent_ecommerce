"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, Field, FormField, PageHeader, Select, Textarea } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

const KEY = ["/api/v1/admin/settings/tax"];
const MISSING = ["/api/v1/admin/tax/missing-products"];

function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

function errText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return Object.keys(err.fields).length ? "Please fix the highlighted fields." : err.message;
  return err instanceof Error ? err.message : "Something went wrong.";
}

export function rateLabel(rate: string): string {
  return `${Number(rate)}%`;
}

export function TaxSettingsScreen() {
  const q = useQuery({ queryKey: KEY, queryFn: async ({ signal }) => (await adminApi.settingsTaxRetrieve({ signal })).data });
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Tax (GST)"
        description="Issue GST tax invoices. Your prices already include tax: customers pay the same amount, and invoices show how much of it is GST."
      />
      {q.data ? <TaxForm initial={q.data} /> : <p className="text-sm text-muted-foreground">Loading…</p>}
      {q.data?.gst_enabled ? <MissingProducts /> : null}
    </div>
  );
}

function TaxForm({ initial }: { initial: adminApi.TaxSettings }) {
  const qc = useQueryClient();
  const [v, setV] = useState({
    gst_enabled: initial.gst_enabled,
    gstin: initial.gstin,
    legal_name: initial.legal_name,
    address: initial.address,
    shipping_gst_rate: initial.shipping_gst_rate,
    invoice_prefix: initial.invoice_prefix,
  });
  const set = <K extends keyof typeof v>(k: K, value: (typeof v)[K]) => setV((s) => ({ ...s, [k]: value }));
  const save = useMutation({
    mutationFn: async () => (await adminApi.settingsTaxPartialUpdate(v)).data,
    onSuccess: (d) => {
      // Not remounting the form keeps the "saved" message; show the values as the server stored them.
      setV({ gst_enabled: d.gst_enabled, gstin: d.gstin, legal_name: d.legal_name, address: d.address, shipping_gst_rate: d.shipping_gst_rate, invoice_prefix: d.invoice_prefix });
      qc.setQueryData(KEY, d);
      void qc.invalidateQueries({ queryKey: MISSING });
    },
  });
  const errs = fieldErrors(save.error);

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          GST registration
          {initial.gst_enabled ? <Badge tone="success">Tax invoices on</Badge> : <Badge tone="neutral">Off</Badge>}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          {save.error ? <Alert variant="destructive">{errText(save.error)}</Alert> : null}
          {save.isSuccess ? <Alert variant="success">Tax settings saved.</Alert> : null}
          <div className="grid items-start gap-4 md:grid-cols-2">
            <FormField
              label="GSTIN"
              name="gstin"
              placeholder="29ABCDE1234F1Z5"
              value={v.gstin}
              error={errs.gstin}
              hint={initial.state_name ? `Registered in ${initial.state_name} (${initial.state_code}).` : "Your 15-character GST number."}
              onChange={(e) => set("gstin", e.target.value.toUpperCase())}
            />
            <FormField label="Legal name" name="legal-name" placeholder="As on your GST certificate" value={v.legal_name} error={errs.legal_name} onChange={(e) => set("legal_name", e.target.value)} />
          </div>
          <Field label="Registered address" htmlFor="tax-address" error={errs.address}>
            <Textarea id="tax-address" rows={3} value={v.address} maxLength={500} onChange={(e) => set("address", e.target.value)} />
          </Field>
          <div className="grid items-start gap-4 md:grid-cols-2">
            <Field label="GST on shipping" htmlFor="shipping-rate" error={errs.shipping_gst_rate}>
              <Select id="shipping-rate" value={String(Number(v.shipping_gst_rate))} onChange={(e) => set("shipping_gst_rate", e.target.value)}>
                {initial.allowed_rates.map((r) => (
                  <option key={r} value={String(Number(r))}>{rateLabel(r)}</option>
                ))}
              </Select>
            </Field>
            <FormField
              label="Invoice number prefix"
              name="invoice-prefix"
              value={v.invoice_prefix}
              error={errs.invoice_prefix}
              hint={`Invoices are numbered ${v.invoice_prefix || "INV"}/2026-27/00001, restarting each financial year.`}
              onChange={(e) => set("invoice_prefix", e.target.value.toUpperCase())}
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={v.gst_enabled} onChange={(e) => set("gst_enabled", e.target.checked)} /> Issue GST tax invoices for new orders
          </label>
          <p className="text-xs text-muted-foreground">
            Every product needs a GST rate, set on the product or on its category. Orders within your state show CGST and SGST; orders to other states show IGST.
            Ask your accountant to check a sample invoice before you start.
          </p>
          <div>
            <Button type="submit" disabled={save.isPending}>Save tax settings</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function MissingProducts() {
  const q = useQuery({ queryKey: MISSING, queryFn: async ({ signal }) => (await adminApi.taxMissingProductsList({ signal })).data });
  if (!q.data) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Products without a GST rate</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-2 text-sm">
        {q.data.length === 0 ? (
          <p className="text-muted-foreground">Every product has a GST rate.</p>
        ) : (
          <>
            <Alert variant="destructive">
              These products cannot be ordered until they have a GST rate. Set it on the product, or on its category to cover all its products.
            </Alert>
            <ul className="grid gap-1">
              {q.data.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-2">
                  <Link className="underline" href={`/catalog/products/${p.id}`}>{p.name}</Link>
                  <span className="text-muted-foreground">{p.primary_category_name ?? "No category"}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </CardContent>
    </Card>
  );
}
