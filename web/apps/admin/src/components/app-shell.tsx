"use client";

import { Button, cn } from "@platform/ui";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";

import { useLogout } from "@/features/auth/api";
import { useSession } from "@/features/auth/require-session";
import { useUiStore } from "@/stores/ui-store";

export interface NavItem {
  href: string;
  label: string;
  /** Hidden unless the user holds this permission (the API enforces it regardless). */
  permission?: string;
}

function isActive(current: string, href: string): boolean {
  return href === "/" ? current === "/" : current === href || current.startsWith(`${href}/`);
}

export function AppShell({
  nav,
  banner,
  children,
}: {
  nav: NavItem[];
  banner?: ReactNode;
  children: ReactNode;
}) {
  const { me, surface } = useSession();
  const visibleNav = nav.filter((i) => !i.permission || me.permissions.includes(i.permission));
  const router = useRouter();
  const pathname = usePathname();
  const logout = useLogout(surface);
  const { sidebarOpen, toggleSidebar, closeSidebar } = useUiStore();
  const current = pathname.replace(/^\/(console|tenant)(?=\/|$)/, "") || "/";
  const heading = surface === "console" ? "Platform console" : (me.tenant?.name ?? "Store");

  async function signOut() {
    await logout.mutateAsync().catch(() => undefined);
    router.replace("/login");
  }

  return (
    <div className="min-h-screen md:grid md:grid-cols-[240px_1fr]">
      <aside
        className={cn(
          "border-r border-border bg-muted/40 p-4 md:block",
          sidebarOpen ? "block" : "hidden",
        )}
      >
        <div className="mb-6 text-lg font-semibold">{heading}</div>
        <nav className="grid gap-1" aria-label="Main">
          {visibleNav.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              onClick={closeSidebar}
              aria-current={isActive(current, item.href) ? "page" : undefined}
              className={cn(
                "rounded-md px-3 py-2 text-sm hover:bg-muted",
                isActive(current, item.href) && "bg-muted font-medium",
              )}
            >
              {item.label}
            </Link>
          ))}
        </nav>
      </aside>
      <div className="flex min-w-0 flex-col">
        <header className="flex items-center justify-between border-b border-border px-4 py-3">
          <Button variant="ghost" size="sm" className="md:hidden" onClick={toggleSidebar}>
            Menu
          </Button>
          <span className="truncate text-sm text-muted-foreground">{me.user.email}</span>
          <Button variant="outline" size="sm" onClick={signOut} disabled={logout.isPending}>
            Sign out
          </Button>
        </header>
        {banner}
        <main className="p-6">{children}</main>
      </div>
    </div>
  );
}
