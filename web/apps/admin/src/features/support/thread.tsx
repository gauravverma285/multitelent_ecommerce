"use client";

import { Badge, Button, Field, Textarea } from "@platform/ui";
import { useState } from "react";

import { STATUS_TONE, formatDateTime } from "@/lib/format";

export interface ThreadMessage {
  id: string;
  author_name: string;
  side: string;
  body: string;
  is_internal: boolean;
  created_at: string;
}

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONE[status] ?? "neutral"}>{status}</Badge>;
}

export function Thread({ messages }: { messages: readonly ThreadMessage[] }) {
  return (
    <ol className="grid gap-3">
      {messages.map((m) => (
        <li
          key={m.id}
          className={
            m.is_internal
              ? "rounded-lg border border-amber-300 bg-amber-50 p-3"
              : m.side === "platform"
                ? "rounded-lg border border-border bg-muted p-3"
                : "rounded-lg border border-border p-3"
          }
        >
          <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span className="font-medium text-foreground">{m.author_name}</span>
            <span>{m.side === "platform" ? "Platform support" : "Store"}</span>
            {m.is_internal ? <Badge tone="warning">internal note</Badge> : null}
            <span>{formatDateTime(m.created_at)}</span>
          </div>
          <p className="whitespace-pre-line text-sm">{m.body}</p>
        </li>
      ))}
    </ol>
  );
}

export function ReplyBox({
  onSend,
  pending,
  allowInternal = false,
  disabled = false,
}: {
  onSend: (body: string, internal: boolean) => Promise<unknown>;
  pending: boolean;
  allowInternal?: boolean;
  disabled?: boolean;
}) {
  const [body, setBody] = useState("");
  const [internal, setInternal] = useState(false);
  return (
    <form
      className="grid gap-3"
      onSubmit={async (e) => {
        e.preventDefault();
        await onSend(body, internal).then(() => {
          setBody("");
          setInternal(false);
        }, () => undefined);
      }}
    >
      <Field label="Reply" htmlFor="reply">
        <Textarea id="reply" value={body} onChange={(e) => setBody(e.target.value)} disabled={disabled} maxLength={10000} />
      </Field>
      <div className="flex items-center justify-between">
        {allowInternal ? (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={internal} onChange={(e) => setInternal(e.target.checked)} />
            Internal note (not visible to the store)
          </label>
        ) : (
          <span />
        )}
        <Button type="submit" disabled={pending || disabled || !body.trim()}>
          {internal ? "Add note" : "Send reply"}
        </Button>
      </div>
    </form>
  );
}
