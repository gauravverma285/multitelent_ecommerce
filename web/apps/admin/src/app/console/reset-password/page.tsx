import { Suspense } from "react";

import { StaffResetPassword } from "@/features/auth/password-reset";

export const metadata = { title: "Choose a password" };

export default function Page() {
  return (
    <Suspense>
      <StaffResetPassword surface="console" />
    </Suspense>
  );
}
