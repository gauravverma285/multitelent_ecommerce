"use client";

import Link from "next/link";
import { useState } from "react";

import { apiErrorText, useCartMutations } from "./hooks";

type Field = { id: string; label: string; kind: string; is_required: boolean; max_length: number };

export function AddToCart({ variantId, soldOut, fields }: { variantId: string | undefined; soldOut: boolean; fields: Field[] }) {
  const { add } = useCartMutations();
  const [quantity, setQuantity] = useState(1);
  const [values, setValues] = useState<Record<string, string>>({});
  const [added, setAdded] = useState(false);
  const missing = fields.some((f) => f.is_required && !values[f.id]?.trim());
  return (
    <form
      className="grid gap-3"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!variantId) return;
        setAdded(false);
        const customization = Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim()));
        await add.mutateAsync({ variant: variantId, quantity, customization }).then(() => setAdded(true), () => undefined);
      }}
    >
      {fields.map((f) => (
        <label key={f.id} className="grid gap-1 text-sm">
          <span>{f.label}{f.is_required ? " *" : ""}</span>
          {f.kind === "textarea" ? (
            <textarea maxLength={f.max_length} className="rounded-md border border-border px-3 py-2" value={values[f.id] ?? ""}
              onChange={(e) => setValues((s) => ({ ...s, [f.id]: e.target.value }))} />
          ) : (
            <input maxLength={f.max_length} className="rounded-md border border-border px-3 py-2" value={values[f.id] ?? ""}
              onChange={(e) => setValues((s) => ({ ...s, [f.id]: e.target.value }))} />
          )}
        </label>
      ))}
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm">
          Quantity
          <input type="number" min={1} max={99} value={quantity} aria-label="Quantity"
            onChange={(e) => setQuantity(Math.max(1, Math.min(99, Number(e.target.value) || 1)))}
            className="w-20 rounded-md border border-border px-2 py-2" />
        </label>
        <button type="submit" disabled={soldOut || !variantId || missing || add.isPending}
          className="rounded-md bg-primary px-6 py-2.5 font-medium text-primary-foreground disabled:opacity-50">
          {soldOut ? "Sold out" : add.isPending ? "Adding…" : "Add to cart"}
        </button>
      </div>
      {add.error ? <p role="alert" className="text-sm text-red-700">{apiErrorText(add.error)}</p> : null}
      {added ? (
        <p role="status" className="text-sm text-green-700">
          Added to your cart. <Link className="underline" href="/cart">View cart</Link>
        </p>
      ) : null}
    </form>
  );
}
