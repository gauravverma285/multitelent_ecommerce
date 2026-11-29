"use client";

import {
  useSupportTicketsList,
  useSupportTicketsMessagesCreate,
  useSupportTicketsPartialUpdate,
  useSupportTicketsRetrieve,
} from "@platform/api-client/platform";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Field,
  PageHeader,
  Select,
  TD,
  TH,
  THead,
  Table,
} from "@platform/ui";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";
import { useInvalidatePrefix } from "@/lib/queries";

import { ReplyBox, StatusBadge, Thread } from "./thread";

const PREFIX = "/api/v1/platform/support/tickets";
type TicketStatus = "open" | "pending" | "resolved" | "closed";
type TicketPriority = "low" | "normal" | "high" | "urgent";

export function ConsoleSupportQueue() {
  const [status, setStatus] = useState<TicketStatus | "">("open");
  const [page, setPage] = useState(1);
  const list = useSupportTicketsList({ page, ...(status ? { status } : {}) });
  const data = list.data?.data;
  return (
    <div>
      <PageHeader title="Support" description="Tickets raised by stores." />
      <div className="mb-4 w-48">
        <Select aria-label="Filter by status" value={status} onChange={(e) => { setPage(1); setStatus(e.target.value as TicketStatus | ""); }}>
          <option value="">All</option>
          <option value="open">Open</option>
          <option value="pending">Waiting on store</option>
          <option value="resolved">Resolved</option>
          <option value="closed">Closed</option>
        </Select>
      </div>
      {list.isError ? <Alert variant="destructive">{list.error.message}</Alert> : null}
      {data && data.results.length === 0 ? <EmptyState>No tickets.</EmptyState> : null}
      {data && data.results.length > 0 ? (
        <Table>
          <THead>
            <tr>
              <TH>Subject</TH>
              <TH>Store</TH>
              <TH>Priority</TH>
              <TH>Status</TH>
              <TH>Last activity</TH>
            </tr>
          </THead>
          <tbody>
            {data.results.map((t) => (
              <tr key={t.id}>
                <TD>
                  <Link className="font-medium hover:underline" href={`/support/${t.id}`}>{t.subject}</Link>
                  <div className="text-xs text-muted-foreground">{t.created_by_email}</div>
                </TD>
                <TD>{t.tenant_slug}</TD>
                <TD><Badge tone={t.priority === "urgent" || t.priority === "high" ? "danger" : "neutral"}>{t.priority}</Badge></TD>
                <TD><StatusBadge status={t.status} /></TD>
                <TD>{formatDateTime(t.last_message_at)}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
      {data && (data.next || data.previous) ? (
        <div className="mt-4 flex justify-end gap-2">
          <Button size="sm" variant="outline" disabled={!data.previous} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button size="sm" variant="outline" disabled={!data.next} onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      ) : null}
    </div>
  );
}

export function ConsoleTicket() {
  const { id } = useParams<{ id: string }>();
  const { me } = useSession();
  const ticket = useSupportTicketsRetrieve(id);
  const reply = useSupportTicketsMessagesCreate();
  const update = useSupportTicketsPartialUpdate();
  const invalidate = useInvalidatePrefix();
  const canEdit = me.permissions.includes("platform.support.edit");
  if (ticket.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (ticket.isError) return <Alert variant="destructive">{ticket.error.message}</Alert>;
  const t = ticket.data.data;
  const refresh = () => invalidate(PREFIX);
  return (
    <div className="grid max-w-3xl gap-6">
      <div>
        <Link href="/support" className="text-sm text-muted-foreground underline">← Support queue</Link>
        <PageHeader title={t.subject} description={<span>{t.tenant_slug} · {t.created_by_email} · <StatusBadge status={t.status} /></span>} />
      </div>
      {canEdit ? (
        <Card>
          <CardContent className="flex flex-wrap items-end gap-4 pt-6">
            <Field label="Status" htmlFor="t-status">
              <Select id="t-status" value={t.status} className="w-44"
                onChange={(e) => update.mutateAsync({ id, data: { status: e.target.value as TicketStatus } }).then(refresh)}>
                <option value="open">Open</option>
                <option value="pending">Waiting on store</option>
                <option value="resolved">Resolved</option>
                <option value="closed">Closed</option>
              </Select>
            </Field>
            <Field label="Priority" htmlFor="t-priority">
              <Select id="t-priority" value={t.priority} className="w-36"
                onChange={(e) => update.mutateAsync({ id, data: { priority: e.target.value as TicketPriority } }).then(refresh)}>
                <option value="low">Low</option>
                <option value="normal">Normal</option>
                <option value="high">High</option>
                <option value="urgent">Urgent</option>
              </Select>
            </Field>
          </CardContent>
        </Card>
      ) : null}
      <Card>
        <CardHeader><CardTitle className="text-base">Conversation</CardTitle></CardHeader>
        <CardContent className="grid gap-4">
          <Thread messages={t.messages} />
          {reply.error ? <Alert variant="destructive">{reply.error.message}</Alert> : null}
          {canEdit ? (
            <ReplyBox
              allowInternal
              disabled={t.status === "closed"}
              pending={reply.isPending}
              onSend={(body, is_internal) =>
                reply.mutateAsync({ id, data: { body, is_internal } }).then(() => {
                  void refresh(); // reload in the background; the box clears right away
                })
              }
            />
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
