import { Suspense } from "react";

import { StaffForgotPassword } from "@/features/auth/password-reset";

export const metadata = { title: "Forgot password" };

export default function Page() {
  return (
    <Suspense>
      <StaffForgotPassword surface="console" />
    </Suspense>
  );
}
