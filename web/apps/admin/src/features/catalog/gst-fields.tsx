"use client";

import { Field, FormField, Select } from "@platform/ui";

/** GST slabs accepted by the server (apps.tax.gst.ALLOWED_RATES). */
export const GST_RATES = ["0", "0.25", "3", "5", "12", "18", "28", "40"] as const;

/** HSN / SAC code and GST rate inputs, shared by the product and category editors. */
export function GstFields({
  idPrefix,
  hsn,
  rate,
  onHsn,
  onRate,
  inheritLabel,
  errors = {},
}: {
  idPrefix: string;
  hsn: string;
  rate: string | null;
  onHsn: (value: string) => void;
  onRate: (value: string | null) => void;
  inheritLabel: string;
  errors?: { hsn_code?: string; gst_rate?: string };
}) {
  return (
    <div className="grid items-start gap-4 md:grid-cols-2">
      <FormField
        label="HSN / SAC code"
        name={`${idPrefix}-hsn`}
        inputMode="numeric"
        maxLength={8}
        value={hsn}
        error={errors.hsn_code}
        hint="4, 6 or 8 digits. Shown on GST invoices."
        onChange={(e) => onHsn(e.target.value.replace(/\D/g, ""))}
      />
      <Field label="GST rate" htmlFor={`${idPrefix}-gst-rate`} error={errors.gst_rate}>
        <Select
          id={`${idPrefix}-gst-rate`}
          value={rate === null ? "" : String(Number(rate))}
          onChange={(e) => onRate(e.target.value === "" ? null : e.target.value)}
        >
          <option value="">{inheritLabel}</option>
          {GST_RATES.map((r) => (
            <option key={r} value={r}>{r}%</option>
          ))}
        </Select>
      </Field>
    </div>
  );
}
