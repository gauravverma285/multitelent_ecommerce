"use client";

import { ApiError } from "@platform/api-client/http";
import {
  useSupportTicketsCreate,
  useSupportTicketsList,
  useSupportTicketsMessagesCreate,
  useSupportTicketsRetrieve,
} from "@platform/api-client/admin";
import {
  Alert,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Field,
  FormField,
  PageHeader,
  Select,
  TD,
  TH,
  THead,
  Table,
  Textarea,
} from "@platform/ui";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";
import { useInvalidatePrefix } from "@/lib/queries";

import { ReplyBox, StatusBadge, Thread } from "./thread";

const PREFIX = "/api/v1/admin/support/tickets";

export function StoreSupportList() {
  const { me } = useSession();
  const list = useSupportTicketsList();
  const [creating, setCreating] = useState(false);
  const data = list.data?.data;
  const canCreate = me.permissions.includes("support.ticket.create");
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Support"
        description="Ask the platform team for help."
        actions={canCreate ? <Button onClick={() => setCreating(true)}>New ticket</Button> : null}
      />
      {creating ? <NewTicket onClose={() => setCreating(false)} /> : null}
      {list.isError ? <Alert variant="destructive">{list.error.message}</Alert> : null}
      {data && data.results.length === 0 ? <EmptyState>No tickets yet.</EmptyState> : null}
      {data && data.results.length > 0 ? (
        <Table>
          <THead>
            <tr>
              <TH>Subject</TH>
              <TH>Status</TH>
              <TH>Last activity</TH>
            </tr>
          </THead>
          <tbody>
            {data.results.map((t) => (
              <tr key={t.id}>
                <TD><Link className="font-medium hover:underline" href={`/support/${t.id}`}>{t.subject}</Link></TD>
                <TD><StatusBadge status={t.status} /></TD>
                <TD>{formatDateTime(t.last_message_at)}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </div>
  );
}

function NewTicket({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const create = useSupportTicketsCreate();
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [category, setCategory] = useState<"general" | "billing" | "technical" | "account">("general");
  const [priority, setPriority] = useState<"low" | "normal" | "high" | "urgent">("normal");
  const fields = create.error instanceof ApiError ? create.error.fields : {};
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">New ticket</CardTitle></CardHeader>
      <CardContent>
        <form
          className="grid gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            await create
              .mutateAsync({ data: { subject, body, category, priority } })
              .then((res) => router.push(`/support/${res.data.id}`), () => undefined);
          }}
        >
          <FormField label="Subject" name="subject" value={subject} onChange={(e) => setSubject(e.target.value)} error={fields.subject?.join(" ")} />
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Category" htmlFor="category">
              <Select id="category" value={category} onChange={(e) => setCategory(e.target.value as typeof category)}>
                <option value="general">General</option>
                <option value="billing">Billing</option>
                <option value="technical">Technical</option>
                <option value="account">Account</option>
              </Select>
            </Field>
            <Field label="Priority" htmlFor="priority">
              <Select id="priority" value={priority} onChange={(e) => setPriority(e.target.value as typeof priority)}>
                <option value="low">Low</option>
                <option value="normal">Normal</option>
                <option value="high">High</option>
                <option value="urgent">Urgent</option>
              </Select>
            </Field>
          </div>
          <Field label="Describe the problem" htmlFor="body" error={fields.body?.join(" ")}>
            <Textarea id="body" value={body} onChange={(e) => setBody(e.target.value)} maxLength={10000} />
          </Field>
          <div className="flex gap-2">
            <Button type="submit" disabled={create.isPending || !subject || !body}>Send</Button>
            <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

export function StoreTicket() {
  const { id } = useParams<{ id: string }>();
  const { me } = useSession();
  const ticket = useSupportTicketsRetrieve(id);
  const reply = useSupportTicketsMessagesCreate();
  const invalidate = useInvalidatePrefix();
  if (ticket.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (ticket.isError) return <Alert variant="destructive">{ticket.error.message}</Alert>;
  const t = ticket.data.data;
  return (
    <div className="grid max-w-3xl gap-6">
      <div>
        <Link href="/support" className="text-sm text-muted-foreground underline">← All tickets</Link>
        <PageHeader title={t.subject} description={<StatusBadge status={t.status} />} />
      </div>
      <Card>
        <CardContent className="grid gap-4 pt-6">
          <Thread messages={t.messages} />
          {reply.error ? <Alert variant="destructive">{reply.error.message}</Alert> : null}
          {me.permissions.includes("support.ticket.create") ? (
            <ReplyBox
              disabled={t.status === "closed"}
              pending={reply.isPending}
              onSend={(body) =>
                reply.mutateAsync({ id, data: { body } }).then(() => {
                  void invalidate(PREFIX);
                })
              }
            />
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
