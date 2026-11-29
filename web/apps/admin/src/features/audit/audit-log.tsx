"use client";

import * as adminApi from "@platform/api-client/admin";
import * as platformApi from "@platform/api-client/platform";
import { Alert, Button, EmptyState, Input, PageHeader, TD, TH, THead, Table } from "@platform/ui";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { Surface } from "@/lib/host";
import { formatDateTime } from "@/lib/format";

interface Entry {
  id: string;
  created_at: string;
  action: string;
  actor_type: string;
  actor_user_id?: string | null;
  target_type?: string;
  target_id?: string;
  changes?: unknown;
  ip_address?: string | null;
  tenant_id?: string | null;
}

/** Cursor-paginated audit browser for the console (all tenants) or a store (its own entries). */
export function AuditLogPage({ surface }: { surface: Surface }) {
  const [action, setAction] = useState("");
  const [tenant, setTenant] = useState("");
  const [applied, setApplied] = useState({ action: "", tenant: "" });

  const query = useInfiniteQuery({
    queryKey: [`/api/v1/${surface === "console" ? "platform" : "admin"}/audit-logs`, applied],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) => {
      const params = {
        ...(applied.action ? { action: applied.action } : {}),
        ...(pageParam ? { cursor: pageParam } : {}),
      };
      const res =
        surface === "console"
          ? await platformApi.auditLogsList(
              { ...params, ...(applied.tenant ? { tenant: applied.tenant } : {}) },
              { signal },
            )
          : await adminApi.auditLogsList(params, { signal });
      return res.data as { next?: string | null; results: Entry[] };
    },
    getNextPageParam: (last) => (last.next ? new URL(last.next, "http://x").searchParams.get("cursor") ?? undefined : undefined),
  });
  const rows = query.data?.pages.flatMap((p) => p.results) ?? [];

  return (
    <div>
      <PageHeader title="Audit log" description="Security-relevant events. Entries cannot be edited or deleted." />
      <form
        className="mb-4 flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setApplied({ action: action.trim(), tenant: tenant.trim() });
        }}
      >
        <Input aria-label="Action" placeholder="Action, e.g. auth.* or tenant.created" value={action} onChange={(e) => setAction(e.target.value)} className="max-w-xs" />
        {surface === "console" ? (
          <Input aria-label="Store" placeholder="Store subdomain, or 'platform'" value={tenant} onChange={(e) => setTenant(e.target.value)} className="max-w-xs" />
        ) : null}
        <Button type="submit" variant="outline">Filter</Button>
      </form>
      {query.isError ? <Alert variant="destructive">{query.error.message}</Alert> : null}
      {!query.isPending && rows.length === 0 ? <EmptyState>No entries.</EmptyState> : null}
      {rows.length > 0 ? (
        <Table>
          <THead>
            <tr>
              <TH>When</TH>
              <TH>Action</TH>
              <TH>Actor</TH>
              <TH>Target</TH>
              <TH>Details</TH>
            </tr>
          </THead>
          <tbody>
            {rows.map((e) => (
              <tr key={e.id}>
                <TD className="whitespace-nowrap">{formatDateTime(e.created_at)}</TD>
                <TD><code>{e.action}</code></TD>
                <TD className="text-xs">
                  {e.actor_type}
                  {e.actor_user_id ? <div className="text-muted-foreground">{e.actor_user_id.slice(0, 8)}…</div> : null}
                  {e.ip_address ? <div className="text-muted-foreground">{e.ip_address}</div> : null}
                </TD>
                <TD className="text-xs">{e.target_type}{e.target_id ? ` · ${e.target_id.slice(0, 8)}…` : ""}</TD>
                <TD className="max-w-sm text-xs">
                  <code className="break-all">{e.changes && Object.keys(e.changes as object).length ? JSON.stringify(e.changes) : ""}</code>
                </TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
      {query.hasNextPage ? (
        <div className="mt-4 flex justify-center">
          <Button variant="outline" onClick={() => query.fetchNextPage()} disabled={query.isFetchingNextPage}>
            Load more
          </Button>
        </div>
      ) : null}
    </div>
  );
}
