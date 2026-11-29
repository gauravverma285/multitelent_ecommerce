"use client";

import { ApiError } from "@platform/api-client/http";
import { Alert } from "@platform/ui";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, type ReactNode } from "react";

import type { Surface } from "@/lib/host";

import { useMe, type Me } from "./api";

const SessionContext = createContext<{ me: Me; surface: Surface } | null>(null);

export function useSession() {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession must be used inside <RequireSession>.");
  return ctx;
}

/** Strip the internal route-group prefix so redirects use public paths. */
function publicPath(pathname: string): string {
  return pathname.replace(/^\/(console|tenant)(?=\/|$)/, "") || "/";
}

/**
 * Client-side session gate (UX only). Every API call is authorized by the
 * backend regardless of what this component renders.
 */
export function RequireSession({ surface, children }: { surface: Surface; children: ReactNode }) {
  const me = useMe(surface);
  const router = useRouter();
  const pathname = usePathname();
  const unauthenticated = me.error instanceof ApiError && me.error.status === 401;

  useEffect(() => {
    if (unauthenticated) {
      router.replace(`/login?next=${encodeURIComponent(publicPath(pathname))}`);
    }
  }, [unauthenticated, pathname, router]);

  if (me.isPending || unauthenticated) {
    return (
      <div className="flex min-h-screen items-center justify-center text-muted-foreground">
        Loading…
      </div>
    );
  }
  if (me.isError) {
    return (
      <div className="mx-auto max-w-md p-8">
        <Alert variant="destructive">
          Could not load your session. {me.error instanceof Error ? me.error.message : ""}
        </Alert>
      </div>
    );
  }
  return <SessionContext.Provider value={{ me: me.data, surface }}>{children}</SessionContext.Provider>;
}
