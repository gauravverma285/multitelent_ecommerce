import { Suspense } from "react";

import { ForgotPasswordForm } from "@/features/auth/token-forms";

export const metadata = { title: "Forgot password" };

export default function Page() {
  return (
    <Suspense>
      <ForgotPasswordForm />
    </Suspense>
  );
}
