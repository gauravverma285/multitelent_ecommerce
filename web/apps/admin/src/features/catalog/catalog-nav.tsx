"use client";

import { cn } from "@platform/ui";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { useSession } from "@/features/auth/require-session";

const TABS: { href: string; label: string; permission: string[] }[] = [
  { href: "/catalog/products", label: "Products", permission: ["catalog.product.view"] },
  { href: "/catalog/categories", label: "Categories", permission: ["catalog.category.view"] },
  { href: "/catalog/attributes", label: "Attributes", permission: ["catalog.attribute.view"] },
  { href: "/catalog/import", label: "Import / export", permission: ["catalog.product.import", "catalog.product.export"] },
];

/** Tabs between the catalog screens (only those the user may open). */
export function CatalogNav() {
  const { me } = useSession();
  const path = usePathname();
  return (
    <nav aria-label="Catalog" className="flex gap-1 border-b border-border">
      {TABS.filter((t) => t.permission.some((p) => me.permissions.includes(p))).map((t) => {
        const active = path.startsWith(t.href);
        return (
          <Link
            key={t.href}
            href={t.href}
            aria-current={active ? "page" : undefined}
            className={cn("-mb-px border-b-2 px-3 py-2 text-sm", active ? "border-primary font-medium" : "border-transparent text-muted-foreground hover:text-foreground")}
          >
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}
