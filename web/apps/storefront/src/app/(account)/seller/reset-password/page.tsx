import { Suspense } from "react";

import { SellerResetForm } from "@/features/marketplace/seller-forms";

export const metadata = { title: "Set your seller password", robots: { index: false } };

export default function Page() {
  return (
    <Suspense>
      <SellerResetForm />
    </Suspense>
  );
}
