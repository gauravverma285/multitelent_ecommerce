"use client";

import Link from "next/link";

import { useCustomer } from "@/features/auth/hooks";
import { useCart } from "@/features/cart/hooks";

/** The only client part of the header: depends on the signed-in customer. */
export function AccountLinks() {
  const { customer, isLoading } = useCustomer();
  const cart = useCart();
  const count = cart.data?.item_count ?? 0;
  const cartLink = (
    <Link href="/cart" aria-label={`Cart, ${count} item${count === 1 ? "" : "s"}`}>
      Cart{count ? ` (${count})` : ""}
    </Link>
  );
  if (isLoading) return <span className="w-24" aria-hidden />;
  return customer ? (
    <>
      {cartLink}
      <Link href="/wishlist">Wishlist</Link>
      <Link href="/account">{customer.first_name || "My account"}</Link>
    </>
  ) : (
    <>
      {cartLink}
      <Link href="/login">Sign in</Link>
      <Link href="/register" className="rounded-md bg-accent px-3 py-1.5 text-black">
        Create account
      </Link>
    </>
  );
}
