import { Suspense } from "react";

import { LoginScreen } from "@/features/auth/login-screen";

export const metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <Suspense>
      <LoginScreen surface="console" />
    </Suspense>
  );
}
