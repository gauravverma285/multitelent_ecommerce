import { Suspense } from "react";

import { OrderView } from "@/features/cart/orders-view";

export const metadata = { title: "Order", robots: { index: false } };

export default async function Page({ params }: { params: Promise<{ number: string }> }) {
  const { number } = await params;
  return (
    <Suspense>
      <OrderView number={number} />
    </Suspense>
  );
}
