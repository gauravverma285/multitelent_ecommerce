"use client";

import {
  accountWishlistCreate,
  accountWishlistDestroy,
  accountWishlistList,
  getAccountWishlistListQueryKey,
} from "@platform/api-client/store";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { useCustomer } from "@/features/auth/hooks";

/** The signed-in customer's wishlist (shared by the button and the wishlist page). */
export function useWishlist(enabled: boolean) {
  return useQuery({
    queryKey: getAccountWishlistListQueryKey(),
    queryFn: async ({ signal }) => (await accountWishlistList({ signal })).data,
    enabled,
  });
}

/** Save / remove a product. Signed-out shoppers are sent to sign in and back. */
export function WishlistButton({ productId, slug }: { productId: string; slug: string }) {
  const { customer, isLoading } = useCustomer();
  const path = usePathname();
  const qc = useQueryClient();
  const list = useWishlist(Boolean(customer));
  const saved = (list.data ?? []).some((i) => i.product.id === productId);
  const toggle = useMutation({
    mutationFn: async () => {
      if (saved) await accountWishlistDestroy(productId);
      else await accountWishlistCreate({ product: slug });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: getAccountWishlistListQueryKey() }),
  });
  if (isLoading) return null;
  if (!customer) {
    return (
      <Link
        href={`/login?next=${encodeURIComponent(path)}`}
        className="inline-flex items-center gap-2 rounded-md border border-border px-4 py-2.5 text-sm"
      >
        ♡ Sign in to save
      </Link>
    );
  }
  return (
    <button
      type="button"
      aria-pressed={saved}
      disabled={toggle.isPending || list.isPending}
      onClick={() => toggle.mutate()}
      className="inline-flex items-center gap-2 rounded-md border border-border px-4 py-2.5 text-sm aria-pressed:border-primary"
    >
      {saved ? "♥ Saved to wishlist" : "♡ Save to wishlist"}
    </button>
  );
}
