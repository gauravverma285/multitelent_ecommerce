"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead, Textarea } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDate, formatDateTime } from "@/lib/format";

import { EMPTY_ISSUE, STATUS_TONE, adjustProblem, issueBody, issueProblem, type IssueForm, type RulesForm, rulesBody, rulesProblem, rupees, sendText, toRulesForm } from "./gift-cards-model";
import { MarketingNav } from "./marketing-screens";

const can = (perms: readonly string[], p: string) => perms.includes(p);
const LIST = "/api/v1/admin/gift-cards";
const localToday = () => new Date().toLocaleDateString("en-CA");

function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

export function GiftCardsScreen() {
  const { me } = useSession();
  const on = me.modules.includes("gift_cards");
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <div className="grid gap-6">
      <MarketingNav />
      <PageHeader
        title="Gift cards"
        description="Issue gift cards with a secret code, emailed to the recipient now or on a date. The code is shown once; after that only its last 4 characters."
      />
      {!on ? (
        <Alert>Gift cards are off for this store. Turn on the Gift cards module in Settings → Modules.</Alert>
      ) : (
        <>
          {can(me.permissions, "gift_cards.card.create") ? <IssueCard onIssued={setSelected} /> : null}
          {can(me.permissions, "gift_cards.card.view") ? (
            <div className="grid gap-4 lg:grid-cols-[1fr_1.1fr]">
              <CardList selected={selected} onSelect={setSelected} />
              {selected ? (
                <CardDetail key={selected} id={selected} canEdit={can(me.permissions, "gift_cards.card.edit")} canSend={can(me.permissions, "gift_cards.card.create")} />
              ) : (
                <Card><CardContent className="pt-6 text-sm text-muted-foreground">Choose a card to see its history.</CardContent></Card>
              )}
            </div>
          ) : null}
          {can(me.permissions, "gift_cards.settings.manage_settings") ? <SettingsCard /> : null}
        </>
      )}
    </div>
  );
}

function IssueCard({ onIssued }: { onIssued: (id: string) => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState<IssueForm>(EMPTY_ISSUE);
  const [problem, setProblem] = useState<string | null>(null);
  const [issued, setIssued] = useState<{ code: string; text: string; amount: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const issue = useMutation({
    mutationFn: async () => (await adminApi.giftCardsCreate(issueBody(form, localToday()) as unknown as adminApi.IssueGiftCardRequest)).data,
    onSuccess: (d) => {
      setIssued({ code: d.code, text: sendText(form, localToday()), amount: rupees(d.card.balance) });
      setForm(EMPTY_ISSUE);
      onIssued(d.card.id);
      void qc.invalidateQueries({ queryKey: [LIST] });
    },
  });
  const errs = fieldErrors(issue.error);
  const set = (k: keyof IssueForm) => (e: { target: { value: string } }) => { setForm({ ...form, [k]: e.target.value }); setProblem(null); };
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Issue a gift card</CardTitle></CardHeader>
      <CardContent className="grid gap-4">
        {issued ? (
          <div className="grid gap-2 rounded-md border border-green-600 bg-green-50 p-4" role="status" aria-label="New gift card">
            <p className="text-sm">{issued.amount} gift card created. Copy the code now: it will not be shown again.</p>
            <p className="font-mono text-2xl tracking-wider" data-testid="gift-card-code">{issued.code}</p>
            <p className="text-sm text-muted-foreground">{issued.text}</p>
            <div className="flex gap-2">
              <Button type="button" variant="outline" onClick={() => { void navigator.clipboard?.writeText(issued.code); setCopied(true); }}>{copied ? "Copied" : "Copy code"}</Button>
              <Button type="button" variant="ghost" onClick={() => { setIssued(null); setCopied(false); }}>Done</Button>
            </div>
          </div>
        ) : (
          <form aria-label="Issue a gift card" className="grid gap-4" onSubmit={(e) => {
            e.preventDefault();
            const p = issueProblem(form, localToday());
            setProblem(p);
            if (!p) issue.mutate();
          }}>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <FormField label="Amount (₹)" name="amount" inputMode="decimal" value={form.amount} error={errs.amount} onChange={set("amount")} />
              <FormField label="Recipient name" name="recipient_name" maxLength={120} value={form.recipient_name} onChange={set("recipient_name")} />
              <FormField label="Recipient email" name="recipient_email" type="email" value={form.recipient_email} error={errs.recipient_email}
                hint="Leave empty to hand the code over yourself." onChange={set("recipient_email")} />
              <FormField label="From" name="sender_name" maxLength={120} value={form.sender_name} hint="Shown in the email. Empty = the store." onChange={set("sender_name")} />
              <FormField label="Send on" name="send_on" type="date" min={localToday()} value={form.send_on} error={errs.send_at}
                hint="Empty = now. Sent at about 9 am." onChange={set("send_on")} />
              <FormField label="Staff note" name="note" maxLength={200} value={form.note} hint="Not shown to the customer." onChange={set("note")} />
            </div>
            <Field label="Message" htmlFor="gift-message">
              <Textarea id="gift-message" maxLength={500} rows={2} value={form.message} onChange={set("message")} />
            </Field>
            {problem ? <Alert variant="destructive">{problem}</Alert> : null}
            {issue.error && !Object.keys(errs).length ? <Alert variant="destructive">{(issue.error as Error).message}</Alert> : null}
            <div><Button type="submit" disabled={issue.isPending}>{issue.isPending ? "Issuing…" : "Issue gift card"}</Button></div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

function CardList({ selected, onSelect }: { selected: string | null; onSelect: (id: string) => void }) {
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const list = useQuery({
    queryKey: [LIST, search, status],
    queryFn: async ({ signal }) => (await adminApi.giftCardsList({ ...(search ? { search } : {}), ...(status ? { status } : {}) }, { signal })).data,
  });
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Cards</CardTitle></CardHeader>
      <CardContent className="grid gap-3">
        {list.data ? (
          <p className="text-sm text-muted-foreground">{list.data.active_count} active · {rupees(list.data.outstanding)} unspent</p>
        ) : null}
        <form className="flex gap-2" role="search" onSubmit={(e) => { e.preventDefault(); setSearch(q.trim()); }}>
          <Input aria-label="Find a card" placeholder="Code, last 4 or recipient" value={q} onChange={(e) => setQ(e.target.value)} />
          <Select aria-label="Status" className="w-36" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            <option value="active">Active</option>
            <option value="disabled">Disabled</option>
            <option value="expired">Expired</option>
          </Select>
          <Button type="submit" variant="outline">Find</Button>
        </form>
        {list.data?.results.length ? (
          <Table aria-label="Gift cards">
            <THead><tr><TH>Card</TH><TH>Recipient</TH><TH className="text-right">Balance</TH><TH>Status</TH></tr></THead>
            <tbody>
              {list.data.results.map((c) => (
                <tr key={c.id} className={c.id === selected ? "bg-muted" : undefined}>
                  <TD>
                    <button type="button" className="font-mono hover:underline" onClick={() => onSelect(c.id)}>•••• {c.last4}</button>
                    <span className="block text-xs text-muted-foreground">until {formatDate(c.expires_on)}</span>
                  </TD>
                  <TD className="text-sm">{c.recipient_name || c.recipient_email || "—"}{c.scheduled ? <span className="block text-xs text-muted-foreground">sends {formatDateTime(c.send_at)}</span> : null}</TD>
                  <TD className="text-right tabular-nums">{rupees(c.balance)}<span className="block text-xs text-muted-foreground">of {rupees(c.initial_value)}</span></TD>
                  <TD><Badge tone={STATUS_TONE[c.status ?? ""] ?? "neutral"}>{c.status_label}</Badge></TD>
                </tr>
              ))}
            </tbody>
          </Table>
        ) : list.data ? <EmptyState>{search || status ? "No card matches." : "No gift cards yet."}</EmptyState> : null}
      </CardContent>
    </Card>
  );
}

const KIND_TONE: Record<string, "neutral" | "success" | "warning" | "danger" | "info"> = {
  issue: "success", redeem: "warning", refund: "info", adjust: "neutral", expire: "neutral",
};

function CardDetail({ id, canEdit, canSend }: { id: string; canEdit: boolean; canSend: boolean }) {
  const qc = useQueryClient();
  const key = [LIST, "detail", id];
  const c = useQuery({ queryKey: key, queryFn: async ({ signal }) => (await adminApi.giftCardsRetrieve(id, { signal })).data });
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const saved = (d: adminApi.GiftCardDetail, text: string) => {
    qc.setQueryData(key, d);
    void qc.invalidateQueries({ queryKey: [LIST], predicate: (q) => q.queryKey[1] !== "detail" });
    setDone(text);
  };
  const adjust = useMutation({
    mutationFn: async () => (await adminApi.giftCardsAdjustCreate(id, { amount: amount.trim(), note: note.trim() })).data,
    onSuccess: (d) => { saved(d, `${Number(amount) > 0 ? "Added" : "Removed"} ${rupees(Math.abs(Number(amount)))}.`); setAmount(""); setNote(""); },
  });
  const status = useMutation({
    mutationFn: async (active: boolean) => (await adminApi.giftCardsStatusCreate(id, { active })).data,
    onSuccess: (d) => saved(d, d.status === "active" ? "Card enabled." : "Card disabled. It cannot be used until it is enabled again."),
  });
  const resend = useMutation({
    mutationFn: async () => { await adminApi.giftCardsResendCreate(id); },
    onSuccess: () => setDone("The email is on its way."),
  });
  if (!c.data) return <Card><CardContent className="pt-6 text-sm text-muted-foreground">Loading…</CardContent></Card>;
  const d = c.data;
  const error = adjust.error ?? status.error ?? resend.error;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base"><span className="font-mono">•••• {d.last4}</span><Badge tone={STATUS_TONE[d.status ?? ""] ?? "neutral"}>{d.status_label}</Badge></CardTitle>
        <p className="text-sm text-muted-foreground">
          {d.recipient_name || d.recipient_email ? `For ${[d.recipient_name, d.recipient_email].filter(Boolean).join(" · ")}` : "No recipient"}
          {d.sender_name ? ` · from ${d.sender_name}` : ""}
        </p>
      </CardHeader>
      <CardContent className="grid gap-4">
        <dl className="grid grid-cols-3 gap-2 text-sm" aria-label="Card summary">
          <div><dt className="text-muted-foreground">Balance</dt><dd className="text-lg font-semibold tabular-nums">{rupees(d.balance)}</dd></div>
          <div><dt className="text-muted-foreground">Issued for</dt><dd className="text-lg font-semibold tabular-nums">{rupees(d.initial_value)}</dd></div>
          <div><dt className="text-muted-foreground">Expires</dt><dd className="text-lg font-semibold">{formatDate(d.expires_on)}</dd></div>
        </dl>
        <p className="text-sm text-muted-foreground">
          {d.sent_at ? `Emailed ${formatDateTime(d.sent_at)}.` : d.scheduled ? `Will be emailed ${formatDateTime(d.send_at)}.` : d.recipient_email ? "Not emailed yet." : "No email address."}
          {d.message ? ` Message: “${d.message}”` : ""}
          {d.note ? ` Staff note: ${d.note}` : ""}
        </p>
        <div className="flex flex-wrap gap-2">
          {canEdit && d.status !== "expired" ? (
            <Button type="button" variant="outline" disabled={status.isPending} onClick={() => { setDone(null); status.mutate(d.status !== "active"); }}>
              {d.status === "active" ? "Disable card" : "Enable card"}
            </Button>
          ) : null}
          {canSend && d.status === "active" && d.recipient_email ? (
            <Button type="button" variant="outline" disabled={resend.isPending} onClick={() => { setDone(null); resend.mutate(); }}>Resend email</Button>
          ) : null}
        </div>
        {canEdit && d.status !== "expired" ? (
          <form aria-label="Adjust balance" className="grid gap-2 rounded-md border p-3" onSubmit={(e) => {
            e.preventDefault(); setDone(null);
            const p = adjustProblem(amount, note, Number(d.balance));
            setProblem(p);
            if (!p) adjust.mutate();
          }}>
            <div className="grid gap-2 sm:grid-cols-[9rem_1fr]">
              <FormField label="Amount (₹)" name="adjust_amount" inputMode="decimal" placeholder="e.g. 100 or -50" value={amount} onChange={(e) => setAmount(e.target.value)} />
              <FormField label="Reason" name="adjust_note" maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />
            </div>
            {problem ? <Alert variant="destructive">{problem}</Alert> : null}
            <div><Button type="submit" variant="outline" disabled={adjust.isPending}>Adjust balance</Button></div>
          </form>
        ) : null}
        {error ? <Alert variant="destructive">{(error as Error).message}</Alert> : null}
        {done ? <Alert variant="success">{done}</Alert> : null}
        <Table aria-label="Card history">
          <THead><tr><TH>When</TH><TH>What</TH><TH className="text-right">Amount</TH><TH className="text-right">Balance</TH></tr></THead>
          <tbody>
            {d.entries.map((e) => (
              <tr key={e.id}>
                <TD className="whitespace-nowrap text-xs">{formatDateTime(e.created_at)}</TD>
                <TD>
                  <Badge tone={KIND_TONE[e.kind] ?? "neutral"}>{e.kind_label}</Badge>
                  <span className="block text-xs text-muted-foreground">{[e.order_number && `Order ${e.order_number}`, e.note].filter(Boolean).join(" · ")}</span>
                </TD>
                <TD className="text-right tabular-nums">{Number(e.amount) > 0 ? "+" : "−"}{rupees(Math.abs(Number(e.amount)))}</TD>
                <TD className="text-right tabular-nums">{rupees(e.balance_after)}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      </CardContent>
    </Card>
  );
}

function SettingsCard() {
  const qc = useQueryClient();
  const key = ["/api/v1/admin/gift-cards/settings"];
  const s = useQuery({ queryKey: key, queryFn: async ({ signal }) => (await adminApi.giftCardsSettingsRetrieve({ signal })).data });
  if (!s.data) return null;
  return <SettingsForm initial={toRulesForm(s.data)} onSaved={(d) => qc.setQueryData(key, d)} />;
}

function SettingsForm({ initial, onSaved }: { initial: RulesForm; onSaved: (d: adminApi.GiftCardSettings) => void }) {
  const [form, setForm] = useState<RulesForm>(initial);
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const save = useMutation({
    mutationFn: async () => (await adminApi.giftCardsSettingsPartialUpdate(rulesBody(form) as unknown as adminApi.PatchedGiftCardSettingsWriteRequest)).data,
    onSuccess: (d) => { setSaved(true); onSaved(d); },
    onMutate: () => setSaved(false),
  });
  const errs = fieldErrors(save.error);
  const set = (k: keyof RulesForm) => (e: { target: { value: string } }) => { setForm({ ...form, [k]: e.target.value }); setSaved(false); };
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Rules</CardTitle></CardHeader>
      <CardContent>
        <form aria-label="Gift card rules" className="grid gap-4" onSubmit={(e) => {
          e.preventDefault();
          const p = rulesProblem(form);
          setProblem(p);
          if (!p) save.mutate();
        }}>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <FormField label="New cards last (months)" name="validity_months" inputMode="numeric" value={form.validity_months} error={errs.validity_months}
              hint="12 to 120. Cards already issued keep their date." onChange={set("validity_months")} />
            <FormField label="Amounts offered (₹)" name="preset_amounts" value={form.preset_amounts} error={errs.preset_amounts}
              hint="Up to 6, separated by commas." onChange={set("preset_amounts")} />
            <FormField label="Smallest other amount (₹)" name="custom_min" inputMode="decimal" value={form.custom_min} error={errs.custom_min} disabled={!form.allow_custom} onChange={set("custom_min")} />
            <FormField label="Largest other amount (₹)" name="custom_max" inputMode="decimal" value={form.custom_max} error={errs.custom_max} disabled={!form.allow_custom} onChange={set("custom_max")} />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.sell_online} onChange={(e) => { setForm({ ...form, sell_online: e.target.checked }); setSaved(false); }} />
            Sell gift cards on the storefront (page /gift-cards, paid online only)
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.allow_custom} onChange={(e) => { setForm({ ...form, allow_custom: e.target.checked }); setSaved(false); }} />
            Customers may choose another amount
          </label>
          <p className="text-xs text-muted-foreground">A gift card sale gets a receipt, not a tax invoice: GST is charged when the card is spent. Please confirm this with your accountant.</p>
          {problem ? <Alert variant="destructive">{problem}</Alert> : null}
          {save.error && !Object.keys(errs).length ? <Alert variant="destructive">{(save.error as Error).message}</Alert> : null}
          {saved ? <Alert variant="success">Gift card rules saved.</Alert> : null}
          <div><Button type="submit" disabled={save.isPending}>Save rules</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}
