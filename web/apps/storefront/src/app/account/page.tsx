import { Suspense } from "react";

import { AccountView } from "@/features/auth/account-view";

export const metadata = { title: "My account" };

export default function Page() {
  return (
    <Suspense>
      <AccountView />
    </Suspense>
  );
}
