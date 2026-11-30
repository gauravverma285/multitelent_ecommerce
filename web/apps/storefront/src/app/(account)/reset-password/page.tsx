import { Suspense } from "react";

import { ResetPasswordForm } from "@/features/auth/token-forms";

export const metadata = { title: "Reset password" };

export default function Page() {
  return (
    <Suspense>
      <ResetPasswordForm />
    </Suspense>
  );
}
