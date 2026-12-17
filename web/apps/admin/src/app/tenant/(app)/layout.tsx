import type { ReactNode } from "react";

import { AppShell, type NavItem } from "@/components/app-shell";
import { RequireSession } from "@/features/auth/require-session";
import { AnnouncementsBanner } from "@/features/store/plan-and-modules";

const NAV: NavItem[] = [
  { href: "/", label: "Dashboard" },
  { href: "/builder", label: "Online store", permission: "builder.page.view" },
  { href: "/catalog/products", label: "Products", permission: "catalog.product.view" },
  { href: "/catalog/categories", label: "Categories", permission: "catalog.category.view" },
  { href: "/catalog/attributes", label: "Attributes", permission: "catalog.attribute.view" },
  { href: "/analytics", label: "Analytics", permission: "analytics.report.view" },
  { href: "/pos", label: "Point of sale", permission: "pos.sale.create" },
  { href: "/orders", label: "Orders", permission: "orders.order.view" },
  { href: "/marketing", label: "Marketing", permission: "marketing.coupon.view" },
  { href: "/marketplace", label: "Marketplace", permission: "marketplace.seller.view" },
  { href: "/inventory", label: "Inventory", permission: "inventory.stock.view" },
  { href: "/plan", label: "Plan & usage", permission: "tenant.subscription.view" },
  { href: "/modules", label: "Modules", permission: "tenant.module.view" },
  { href: "/settings/email", label: "Email settings", permission: "tenant.email.manage_settings" },
  { href: "/settings/tax", label: "Tax (GST)", permission: "tax.settings.manage_settings" },
  { href: "/settings/integrations", label: "Integrations", permission: "integrations.account.manage_settings" },
  { href: "/settings/webhooks", label: "Webhooks", permission: "webhooks.endpoint.manage_settings" },
  { href: "/settings/api-keys", label: "API keys", permission: "public_api.key.manage_settings" },
  { href: "/settings/policies", label: "Policies", permission: "policies.policy.view" },
  { href: "/support", label: "Support", permission: "support.ticket.view" },
  { href: "/audit", label: "Audit log", permission: "audit.log.view" },
  { href: "/staff", label: "Staff", permission: "staff.user.view" },
  { href: "/roles", label: "Roles", permission: "rbac.role.view" },
  { href: "/teams", label: "Teams", permission: "staff.team.view" },
  { href: "/account", label: "Account" },
];

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <RequireSession surface="tenant">
      <AppShell nav={NAV} banner={<AnnouncementsBanner />}>
        {children}
      </AppShell>
    </RequireSession>
  );
}
