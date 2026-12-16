"use client";

import { Button, Input, cn } from "@platform/ui";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";

import { type VariantRef, errorText, lookupVariant } from "./api";

const TABS = [
  { href: "/inventory", label: "Stock", permission: "inventory.stock.view", exact: true },
  { href: "/inventory/transfers", label: "Transfers", permission: "inventory.stock.view" },
  { href: "/inventory/count-sheets", label: "Count sheets", permission: "inventory.stock.view" },
  { href: "/inventory/counts", label: "Quick counts", permission: "inventory.stock.view" },
  { href: "/inventory/purchase-orders", label: "Purchase orders", permission: "inventory.purchase_order.view" },
  { href: "/inventory/suppliers", label: "Suppliers", permission: "inventory.supplier.view" },
  { href: "/inventory/locations", label: "Locations", permission: "inventory.stock.view" },
  { href: "/inventory/reports", label: "Reports", permission: "inventory.report.view" },
];

export function InventoryNav() {
  const { me } = useSession();
  const path = usePathname();
  return (
    <nav aria-label="Inventory" className="flex flex-wrap gap-1 border-b border-border">
      {TABS.filter((t) => me.permissions.includes(t.permission)).map((t) => {
        const active = t.exact ? path === t.href || path.startsWith("/inventory/stock") : path.startsWith(t.href);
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

/** Scan or type a barcode / SKU to pick a product variant. */
export function VariantPicker({ label = "Barcode or SKU", onPick }: { label?: string; onPick: (v: VariantRef) => void }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const find = async () => {
    if (!code.trim()) return;
    setBusy(true);
    setError(null);
    try {
      onPick(await lookupVariant(code.trim()));
      setCode("");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="grid gap-1">
      <div className="flex gap-2">
        <Input aria-label={label} placeholder={label} value={code} onChange={(e) => setCode(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void find(); } }} />
        <Button type="button" variant="outline" disabled={busy} onClick={() => void find()}>Add</Button>
      </div>
      {error ? <p role="alert" className="text-xs text-destructive">{error}</p> : null}
    </div>
  );
}

export const can = (permissions: readonly string[], p: string) => permissions.includes(p);
