import { Suspense } from "react";

import { UnsubscribeForm } from "@/features/marketing/unsubscribe-form";

export const metadata = { title: "Unsubscribe", robots: { index: false } };

export default function Page() {
  return (
    <Suspense>
      <UnsubscribeForm />
    </Suspense>
  );
}
