"use client";

import Link from "next/link";

import { useCustomer } from "@/features/auth/hooks";

/** The only client part of the header: depends on the signed-in customer. */
export function AccountLinks() {
  const { customer, isLoading } = useCustomer();
  if (isLoading) return <span className="w-24" aria-hidden />;
  return customer ? (
    <>
      <Link href="/wishlist">Wishlist</Link>
      <Link href="/account">{customer.first_name || "My account"}</Link>
    </>
  ) : (
    <>
      <Link href="/login">Sign in</Link>
      <Link href="/register" className="rounded-md bg-accent px-3 py-1.5 text-black">
        Create account
      </Link>
    </>
  );
}
