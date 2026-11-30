import type { ReactNode } from "react";

import { AppShell, type NavItem } from "@/components/app-shell";
import { RequireSession } from "@/features/auth/require-session";

const NAV: NavItem[] = [
  { href: "/", label: "Overview", permission: "platform.analytics.view" },
  { href: "/tenants", label: "Stores", permission: "platform.tenant.view" },
  { href: "/plans", label: "Plans", permission: "platform.plan.view" },
  { href: "/templates", label: "Templates", permission: "platform.template.view" },
  { href: "/section-types", label: "Section types", permission: "platform.section.manage_settings" },
  { href: "/announcements", label: "Announcements", permission: "platform.announcement.view" },
  { href: "/support", label: "Support", permission: "platform.support.view" },
  { href: "/audit", label: "Audit log", permission: "platform.audit.view" },
  { href: "/settings", label: "Settings", permission: "platform.setting.manage_settings" },
  { href: "/staff", label: "Platform staff", permission: "platform.staff.view" },
  { href: "/roles", label: "Roles", permission: "platform.role.view" },
  { href: "/account", label: "Account" },
];

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <RequireSession surface="console">
      <AppShell nav={NAV}>{children}</AppShell>
    </RequireSession>
  );
}
