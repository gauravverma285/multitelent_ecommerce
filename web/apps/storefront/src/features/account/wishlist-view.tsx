"use client";

import { accountWishlistDestroy, getAccountWishlistListQueryKey } from "@platform/api-client/store";
import { ProductCard, type ProductCardData } from "@platform/sections";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";

import { useCustomer } from "@/features/auth/hooks";
import { useWishlist } from "@/features/catalog/wishlist-button";
import { useStore } from "@/features/store/store-context";
import { CompareToggle } from "@/features/catalog/compare";

export function WishlistView() {
  const store = useStore();
  const { customer, isLoading, signedOut } = useCustomer();
  const list = useWishlist(Boolean(customer));
  const qc = useQueryClient();
  const remove = useMutation({
    mutationFn: (id: string) => accountWishlistDestroy(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: getAccountWishlistListQueryKey() }),
  });
  if (isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (signedOut || !customer) {
    return (
      <p>
        <Link className="underline" href="/login?next=/wishlist">Sign in</Link> to see your wishlist.
      </p>
    );
  }
  const items = list.data ?? [];
  const ctx = {
    storeName: store.branding.store_name,
    editing: false,
    currency: store.tenant.currency,
    cardAction: store.modules.includes("comparison") ? (p: ProductCardData) => <CompareToggle id={p.id} name={p.name} compact /> : undefined,
  };
  return (
    <div className="grid gap-6">
      <h1 className="text-3xl font-bold tracking-tight">Wishlist</h1>
      {list.isSuccess && items.length === 0 ? (
        <p className="text-muted-foreground">
          Nothing saved yet. <Link className="underline" href="/search">Browse products</Link>
        </p>
      ) : null}
      <ul aria-label="Wishlist" className="cp-page cp-grid" style={{ ["--cols" as string]: "4", background: "transparent" }}>
        {items.map((i) => (
          <li key={i.product.id} className="grid gap-2">
            <ProductCard product={i.product as unknown as ProductCardData} ctx={ctx} />
            <button type="button" className="text-left text-sm underline" aria-label={`Remove ${i.product.name}`}
              disabled={remove.isPending} onClick={() => remove.mutate(i.product.id)}>
              Remove
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
