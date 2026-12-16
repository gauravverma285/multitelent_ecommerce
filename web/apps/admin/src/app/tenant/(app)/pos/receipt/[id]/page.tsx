import { Suspense } from "react";

import { ReceiptScreen } from "@/features/pos/shift-screens";

export const metadata = { title: "Receipt" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <Suspense><ReceiptScreen id={id} /></Suspense>;
}
