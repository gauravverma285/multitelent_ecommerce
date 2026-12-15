import { Suspense } from "react";

import { OrderView } from "@/features/cart/orders-view";

// A guest's private order page (Phase 11): the key in the link opens the order. The URL holds a
// secret, so it is never indexed and never sent onward as a referrer.
export const metadata = { title: "Your order", robots: { index: false, follow: false }, referrer: "no-referrer" };

export default async function Page({
  params,
  searchParams,
}: {
  params: Promise<{ number: string }>;
  searchParams: Promise<{ key?: string }>;
}) {
  const { number } = await params;
  const { key } = await searchParams;
  return (
    <Suspense>
      <OrderView number={number} guestKey={key ?? ""} />
    </Suspense>
  );
}
