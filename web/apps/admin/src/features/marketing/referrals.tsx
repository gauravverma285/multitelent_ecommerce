"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, Input, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import { MarketingNav } from "./marketing-screens";
import { changed, explain, type ReferralForm, refuseProblem, type Reward, toForm } from "./referrals-model";

const can = (perms: readonly string[], p: string) => perms.includes(p);
const SETTINGS_KEY = ["/api/v1/admin/referrals/settings"];
const LIST_KEY = "/api/v1/admin/referrals";

function fieldErrors(err: unknown): Record<string, string> {
  if (!(err instanceof ApiError)) return {};
  return Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k, v.join(" ")]));
}

const REWARDS: { value: Reward; label: string }[] = [
  { value: "percent", label: "Percent off (single-use coupon)" },
  { value: "amount", label: "Amount off (single-use coupon)" },
  { value: "points", label: "Loyalty points" },
  { value: "none", label: "Nothing" },
];

const STATUS_TONE: Record<string, "neutral" | "success" | "warning" | "danger" | "info"> = {
  pending: "neutral", qualifying: "info", review: "warning", rewarded: "success", refused: "danger",
};

const STATUSES: { value: string; label: string }[] = [
  { value: "", label: "All" },
  { value: "review", label: "Waiting for review" },
  { value: "qualifying", label: "Waiting for the return window" },
  { value: "pending", label: "Waiting for the first order" },
  { value: "rewarded", label: "Rewarded" },
  { value: "refused", label: "Refused" },
];

export function ReferralsScreen() {
  const { me } = useSession();
  const on = me.modules.includes("referrals");
  return (
    <div className="grid gap-6">
      <MarketingNav />
      <PageHeader
        title="Referrals"
        description="Customers share their code or link. Friends get a welcome reward; the customer is rewarded after the friend's first order has passed the return window. Self-referrals, repeat customers and small or returned orders are refused, with the reason kept."
      />
      {!on ? (
        <Alert>Referrals are off for this store. Turn on the Referrals module in Settings → Modules.</Alert>
      ) : (
        <>
          {can(me.permissions, "referrals.settings.manage_settings") ? <SettingsCard /> : null}
          {can(me.permissions, "referrals.referral.view") ? <ReferralList canDecide={can(me.permissions, "referrals.referral.approve")} /> : null}
        </>
      )}
    </div>
  );
}

function SettingsCard() {
  const qc = useQueryClient();
  const s = useQuery({ queryKey: SETTINGS_KEY, queryFn: async ({ signal }) => (await adminApi.referralsSettingsRetrieve({ signal })).data });
  if (!s.data) return null;
  return <SettingsForm initial={toForm(s.data)} onSaved={(d) => qc.setQueryData(SETTINGS_KEY, d)} />;
}

function RewardFields({ who, form, errs, set }: {
  who: "friend" | "referrer";
  form: ReferralForm;
  errs: Record<string, string>;
  set: (patch: Partial<ReferralForm>) => void;
}) {
  const kind = form[`${who}_reward`];
  const valueKey = `${who}_reward_value` as const;
  const title = who === "friend" ? "Invited friend gets" : "Customer who invites gets";
  const valueLabel = kind === "percent" ? "Percent off" : kind === "amount" ? "Amount off (₹)" : "Points";
  return (
    <fieldset className="grid gap-3 rounded-md border p-3">
      <legend className="px-1 text-sm font-medium">{title}</legend>
      <Field label="Reward" htmlFor={`${who}-reward`} error={errs[`${who}_reward`]}>
        <Select id={`${who}-reward`} name={`${who}_reward`} value={kind} onChange={(e) => set({ [`${who}_reward`]: e.target.value as Reward })}>
          {REWARDS.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
        </Select>
      </Field>
      {kind !== "none" ? (
        <FormField label={valueLabel} name={valueKey} inputMode="decimal" value={form[valueKey]} error={errs[valueKey]}
          onChange={(e) => set({ [valueKey]: e.target.value })} />
      ) : null}
      {who === "friend" && (kind === "percent" || kind === "amount") ? (
        <FormField label="Coupon needs an order of at least (₹)" hint="Items, before discounts. 0 for any order." name="friend_min_order" inputMode="decimal"
          value={form.friend_min_order} error={errs.friend_min_order} onChange={(e) => set({ friend_min_order: e.target.value })} />
      ) : null}
    </fieldset>
  );
}

function SettingsForm({ initial, onSaved }: { initial: ReferralForm; onSaved: (d: adminApi.ReferralSettings) => void }) {
  const [form, setForm] = useState<ReferralForm>(initial);
  const [base, setBase] = useState<ReferralForm>(initial);
  const [saved, setSaved] = useState(false);
  const save = useMutation({
    mutationFn: async () => (await adminApi.referralsSettingsPartialUpdate(changed(base, form) as adminApi.PatchedReferralSettingsWriteRequest)).data,
    onSuccess: (d) => { onSaved(d); const next = toForm(d); setBase(next); setForm(next); setSaved(true); },
    onMutate: () => setSaved(false),
  });
  const errs = fieldErrors(save.error);
  const dirty = Object.keys(changed(base, form)).length > 0;
  const set = (patch: Partial<ReferralForm>) => { setForm({ ...form, ...patch }); setSaved(false); };
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Rewards and limits</CardTitle></CardHeader>
      <CardContent>
        <form aria-label="Referral rules" className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          <p className="text-sm text-muted-foreground" aria-live="polite" data-testid="referral-explain">{explain(form)}</p>
          <div className="grid gap-4 md:grid-cols-2">
            <RewardFields who="friend" form={form} errs={errs} set={set} />
            <RewardFields who="referrer" form={form} errs={errs} set={set} />
          </div>
          <div className="grid gap-4 sm:grid-cols-3">
            <FormField label="Friend's first order must be at least (₹)" hint="Items, before discounts, less anything returned." name="min_order_value" inputMode="decimal"
              value={form.min_order_value} error={errs.min_order_value} onChange={(e) => set({ min_order_value: e.target.value })} />
            <FormField label="Rewards a month per customer" hint="Past this, referrals are refused." name="monthly_cap" inputMode="numeric"
              value={form.monthly_cap} error={errs.monthly_cap} onChange={(e) => set({ monthly_cap: e.target.value })} />
            <FormField label="Coupons can be used for (days)" name="coupon_days" inputMode="numeric"
              value={form.coupon_days} error={errs.coupon_days} onChange={(e) => set({ coupon_days: e.target.value })} />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" name="review_required" checked={form.review_required} onChange={(e) => set({ review_required: e.target.checked })} />
            Staff approve each reward before it is given
          </label>
          {save.error && !Object.keys(errs).length ? <Alert variant="destructive">{(save.error as Error).message}</Alert> : null}
          {saved ? <Alert variant="success">Referral rules saved.</Alert> : null}
          <div><Button type="submit" disabled={!dirty || save.isPending}>{save.isPending ? "Saving…" : "Save rules"}</Button></div>
        </form>
      </CardContent>
    </Card>
  );
}

function ReferralList({ canDecide }: { canDecide: boolean }) {
  const [status, setStatus] = useState("");
  const list = useQuery({
    queryKey: [LIST_KEY, status],
    queryFn: async ({ signal }) => (await adminApi.referralsList(status ? { status } : undefined, { signal })).data,
  });
  const d = list.data;
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
      <Card>
        <CardHeader><CardTitle className="text-base">Referrals</CardTitle></CardHeader>
        <CardContent className="grid gap-3">
          {d ? (
            <p className="text-sm text-muted-foreground" data-testid="referral-counts">
              {d.counts.review} waiting for review · {d.counts.qualifying} in the return window · {d.counts.pending} not ordered yet · {d.counts.rewarded} rewarded · {d.counts.refused} refused
            </p>
          ) : null}
          <Field label="Show" htmlFor="referral-status">
            <Select id="referral-status" className="w-64" value={status} onChange={(e) => setStatus(e.target.value)}>
              {STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
            </Select>
          </Field>
          {d && d.results.length === 0 ? <EmptyState>No referrals here yet.</EmptyState> : null}
          {d?.results.length ? (
            <Table aria-label="Referrals">
              <THead><tr><TH>Invited by</TH><TH>Friend</TH><TH>Status</TH><TH>Rewards</TH>{canDecide ? <TH /> : null}</tr></THead>
              <tbody>
                {d.results.map((r) => <Row key={r.id} r={r} canDecide={canDecide} />)}
              </tbody>
            </Table>
          ) : null}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle className="text-base">Top referrers</CardTitle></CardHeader>
        <CardContent>
          {d?.top_referrers.length ? (
            <ol className="grid gap-2 text-sm" aria-label="Top referrers">
              {d.top_referrers.map((t) => (
                <li key={t.customer_id}>
                  <span className="font-medium">{t.name || t.email}</span>
                  {t.name ? <span className="block text-xs text-muted-foreground">{t.email}</span> : null}
                  <span className="block text-xs text-muted-foreground">{t.rewarded} rewarded · {t.waiting} waiting · {t.refused} refused</span>
                </li>
              ))}
            </ol>
          ) : <p className="text-sm text-muted-foreground">Nobody has referred a friend yet.</p>}
        </CardContent>
      </Card>
    </div>
  );
}

function Row({ r, canDecide }: { r: adminApi.ReferralRow; canDecide: boolean }) {
  const qc = useQueryClient();
  const [refusing, setRefusing] = useState(false);
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const refresh = () => void qc.invalidateQueries({ queryKey: [LIST_KEY] });
  const approve = useMutation({ mutationFn: async () => (await adminApi.referralsApproveCreate(r.id)).data, onSuccess: refresh });
  const refuse = useMutation({
    mutationFn: async () => (await adminApi.referralsRefuseCreate(r.id, { reason: reason.trim() })).data,
    onSuccess: () => { setRefusing(false); refresh(); },
  });
  const open = r.status !== "rewarded" && r.status !== "refused";
  const error = (approve.error ?? refuse.error) as Error | null;
  return (
    <tr data-testid={`referral-${r.friend_email}`}>
      <TD className="text-sm">{r.referrer_email}<span className="block text-xs text-muted-foreground">Code {r.code}</span></TD>
      <TD className="text-sm">{r.friend_email}<span className="block text-xs text-muted-foreground">{formatDateTime(r.created_at)}{r.order_number ? ` · order ${r.order_number}` : ""}</span></TD>
      <TD>
        <Badge tone={STATUS_TONE[r.status ?? ""] ?? "neutral"}>{r.status_label}</Badge>
        {r.reason ? <span className="block text-xs text-muted-foreground">{r.reason}</span> : null}
        {r.status === "qualifying" && r.available_at ? <span className="block text-xs text-muted-foreground">Reward due {formatDateTime(r.available_at)}</span> : null}
      </TD>
      <TD className="text-xs">
        {r.friend_coupon_code ? <span className="block">Friend: coupon {r.friend_coupon_code}</span> : r.friend_points ? <span className="block">Friend: {r.friend_points} points</span> : null}
        {r.referrer_coupon_code ? <span className="block">Referrer: coupon {r.referrer_coupon_code}</span> : r.referrer_points ? <span className="block">Referrer: {r.referrer_points} points</span> : null}
      </TD>
      {canDecide ? (
        <TD className="text-right">
          {r.status === "review" ? (
            <Button size="sm" disabled={approve.isPending} onClick={() => approve.mutate()}>Approve</Button>
          ) : null}{" "}
          {open && !refusing ? <Button size="sm" variant="outline" onClick={() => setRefusing(true)}>Refuse</Button> : null}
          {refusing ? (
            <form className="mt-2 grid gap-1 text-left" aria-label="Refuse referral" onSubmit={(e) => {
              e.preventDefault();
              const p = refuseProblem(reason);
              setProblem(p);
              if (!p) refuse.mutate();
            }}>
              <Input aria-label="Reason" placeholder="Reason" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />
              <div className="flex gap-1">
                <Button size="sm" type="submit" variant="destructive" disabled={refuse.isPending}>Refuse</Button>
                <Button size="sm" type="button" variant="ghost" onClick={() => setRefusing(false)}>Cancel</Button>
              </div>
            </form>
          ) : null}
          {problem ? <p className="text-xs text-destructive">{problem}</p> : null}
          {error ? <p className="text-xs text-destructive" role="alert">{error.message}</p> : null}
        </TD>
      ) : null}
    </tr>
  );
}
