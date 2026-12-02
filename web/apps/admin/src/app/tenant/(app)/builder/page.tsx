import { Suspense } from "react";

import { PagesScreen } from "@/features/builder/pages-screen";

export const metadata = { title: "Online store" };

export default function Page() {
  return (
    <Suspense>
      <PagesScreen />
    </Suspense>
  );
}
