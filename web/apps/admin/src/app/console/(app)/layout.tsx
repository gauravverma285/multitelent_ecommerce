import type { ReactNode } from "react";

import { AppShell } from "@/components/app-shell";
import { RequireSession } from "@/features/auth/require-session";

const NAV = [
  { href: "/", label: "Dashboard" },
  { href: "/account", label: "Account" },
];

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <RequireSession surface="console">
      <AppShell nav={NAV}>{children}</AppShell>
    </RequireSession>
  );
}
