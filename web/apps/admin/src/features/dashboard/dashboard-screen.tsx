"use client";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@platform/ui";

import { useSession } from "@/features/auth/require-session";

export function DashboardScreen() {
  const { me, surface } = useSession();
  return (
    <div className="grid gap-6">
      <div>
        <h1 className="text-2xl font-semibold">
          {surface === "console" ? "Platform overview" : `Welcome to ${me.tenant?.name ?? "your store"}`}
        </h1>
        <p className="text-sm text-muted-foreground">
          Phase 1 foundation: authentication, tenant isolation and access control are live.
          {surface === "console"
            ? " Tenant management arrives in Phase 2."
            : " Staff, roles, catalog and storefront tools arrive in later phases."}
        </p>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Your permissions</CardTitle>
            <CardDescription>{me.permissions.length} granted</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="grid gap-1 text-sm">
              {me.permissions.map((p) => (
                <li key={p}>
                  <code>{p}</code>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
        {surface === "tenant" ? (
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Enabled modules</CardTitle>
              <CardDescription>Optional modules stay off until you enable them.</CardDescription>
            </CardHeader>
            <CardContent>
              <ul className="grid gap-1 text-sm">
                {me.modules.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
            </CardContent>
          </Card>
        ) : null}
      </div>
    </div>
  );
}
