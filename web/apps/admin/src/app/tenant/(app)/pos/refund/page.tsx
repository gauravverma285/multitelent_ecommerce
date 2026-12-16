import { Suspense } from "react";

import { TillRefundScreen } from "@/features/pos/shift-screens";

export const metadata = { title: "Refund a sale" };

export default function Page() {
  return <Suspense><TillRefundScreen /></Suspense>;
}
