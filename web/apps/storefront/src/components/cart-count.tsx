"use client";

import { useCart } from "@/features/cart/hooks";

/** Live cart item count for the builder header (empty when the cart is empty). */
export function CartCount() {
  const count = useCart().data?.item_count ?? 0;
  return <>{count > 0 ? count : ""}</>;
}
