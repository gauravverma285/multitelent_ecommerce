"use client";

import Link from "next/link";

import { useCustomer } from "@/features/auth/hooks";
import { useStore } from "@/features/store/store-context";

export function SiteHeader() {
  const store = useStore();
  const { customer, isLoading } = useCustomer();
  return (
    <header className="border-b border-border bg-primary text-primary-foreground">
      <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4">
        <Link href="/" className="text-lg font-semibold">
          {store.branding.store_name}
        </Link>
        <nav className="flex items-center gap-4 text-sm" aria-label="Account">
          {isLoading ? null : customer ? (
            <Link href="/account">{customer.first_name || "My account"}</Link>
          ) : (
            <>
              <Link href="/login">Sign in</Link>
              <Link href="/register" className="rounded-md bg-accent px-3 py-1.5 text-black">
                Create account
              </Link>
            </>
          )}
        </nav>
      </div>
    </header>
  );
}
