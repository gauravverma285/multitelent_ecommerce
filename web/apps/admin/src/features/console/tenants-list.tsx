"use client";

import { useTenantsList } from "@platform/api-client/platform";
import {
  Alert,
  Badge,
  Button,
  EmptyState,
  Input,
  PageHeader,
  Select,
  TD,
  TH,
  THead,
  Table,
} from "@platform/ui";
import Link from "next/link";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { STATUS_TONE, formatDate } from "@/lib/format";

const PAGE_SIZE = 25;

export function TenantsList() {
  const { me } = useSession();
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const list = useTenantsList({
    page,
    page_size: PAGE_SIZE,
    ...(search ? { q: search } : {}),
    ...(status ? { status: status as "active" } : {}),
  });
  const data = list.data?.data;
  const pages = data ? Math.max(1, Math.ceil(data.count / PAGE_SIZE)) : 1;

  return (
    <div>
      <PageHeader
        title="Stores"
        description="Every tenant on the platform."
        actions={
          me.permissions.includes("platform.tenant.create") ? (
            <Button asChild>
              <Link href="/tenants/new">New store</Link>
            </Button>
          ) : null
        }
      />
      <form
        className="mb-4 flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setPage(1);
          setSearch(q.trim());
        }}
      >
        <Input
          aria-label="Search stores"
          placeholder="Search by name, subdomain or domain"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="max-w-sm"
        />
        <Select
          aria-label="Filter by status"
          value={status}
          onChange={(e) => {
            setPage(1);
            setStatus(e.target.value);
          }}
          className="w-44"
        >
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="pending">Pending</option>
          <option value="suspended">Suspended</option>
          <option value="deactivated">Deactivated</option>
        </Select>
        <Button type="submit" variant="outline">
          Search
        </Button>
      </form>

      {list.isError ? <Alert variant="destructive">{list.error.message}</Alert> : null}
      {list.isPending ? <p className="text-sm text-muted-foreground">Loading…</p> : null}
      {data && data.results.length === 0 ? <EmptyState>No stores match.</EmptyState> : null}
      {data && data.results.length > 0 ? (
        <>
          <Table>
            <THead>
              <tr>
                <TH>Store</TH>
                <TH>Domain</TH>
                <TH>Status</TH>
                <TH>Plan</TH>
                <TH>Created</TH>
              </tr>
            </THead>
            <tbody>
              {data.results.map((t) => (
                <tr key={t.id}>
                  <TD>
                    <Link href={`/tenants/${t.id}`} className="font-medium underline-offset-4 hover:underline">
                      {t.name}
                    </Link>
                    <div className="text-xs text-muted-foreground">{t.slug}</div>
                  </TD>
                  <TD>{t.primary_domain ?? "—"}</TD>
                  <TD>
                    <Badge tone={STATUS_TONE[t.status] ?? "neutral"}>{t.status}</Badge>
                  </TD>
                  <TD>
                    {t.subscription ? (
                      <span>
                        {t.subscription.plan_name}{" "}
                        <Badge tone={STATUS_TONE[t.subscription.status] ?? "neutral"}>
                          {t.subscription.status}
                        </Badge>
                      </span>
                    ) : (
                      <span className="text-muted-foreground">None</span>
                    )}
                  </TD>
                  <TD>{formatDate(t.created_at)}</TD>
                </tr>
              ))}
            </tbody>
          </Table>
          <div className="mt-4 flex items-center justify-between text-sm">
            <span className="text-muted-foreground">
              {data.count} store{data.count === 1 ? "" : "s"} · page {page} of {pages}
            </span>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                Previous
              </Button>
              <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>
                Next
              </Button>
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
