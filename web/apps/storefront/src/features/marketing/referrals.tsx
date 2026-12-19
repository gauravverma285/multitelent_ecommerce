"use client";

import * as storeApi from "@platform/api-client/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@platform/ui";
import { useQuery } from "@tanstack/react-query";
import { useState, useSyncExternalStore } from "react";

import { useCustomer } from "@/features/auth/hooks";
import { useStore } from "@/features/store/store-context";
import { shareLinks } from "@/lib/referrals";

/** The store's referral offer and, when signed in, the customer's code and referrals. */
export function useReferrals() {
  const { customer } = useCustomer();
  return useQuery({
    queryKey: ["/api/v1/store/referrals", customer?.id ?? "guest"],
    queryFn: async ({ signal }) => (await storeApi.referralsRetrieve({ signal })).data,
    staleTime: 60_000,
  });
}

const TONE: Record<string, "neutral" | "success" | "info" | "warning" | "danger"> = {
  pending: "neutral", qualifying: "info", review: "info", rewarded: "success", refused: "neutral",
};
const noop = () => () => undefined;
const dateFmt = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric" });

/** Account page: the customer's code, link, share buttons and the friends they invited. */
export function ReferralCard() {
  const store = useStore();
  const q = useReferrals();
  const origin = useSyncExternalStore(noop, () => window.location.origin, () => "");
  const canShare = useSyncExternalStore(noop, () => typeof navigator.share === "function", () => false);
  const [copied, setCopied] = useState(false);
  const d = q.data;
  if (!d?.enabled || !d.account) return null;
  const a = d.account;
  const link = `${origin}${a.link_path}`;
  const share = shareLinks(link, store.branding.store_name, d.friend_offer);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  return (
    <Card>
      <CardHeader><CardTitle>Invite friends</CardTitle></CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <p>
          {d.friend_offer ? <>Friends who join with your link get {d.friend_offer}. </> : null}
          {d.referrer_offer ? <>You get {d.referrer_offer} for each friend once their first order has passed the return period.</> : null}
        </p>
        <dl className="grid gap-1">
          <dt className="text-muted-foreground">Your code</dt>
          <dd className="font-mono text-lg font-semibold tracking-wider" data-testid="referral-code">{a.code}</dd>
          <dt className="text-muted-foreground">Your link</dt>
          <dd className="break-all" data-testid="referral-link">{origin ? link : a.link_path}</dd>
        </dl>
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" onClick={copy}>{copied ? "Copied" : "Copy link"}</Button>
          <a className="inline-flex h-9 items-center rounded-md border border-border px-3" href={share.whatsapp} target="_blank" rel="noopener noreferrer">WhatsApp</a>
          <a className="inline-flex h-9 items-center rounded-md border border-border px-3" href={share.email}>Email</a>
          {canShare ? (
            <Button type="button" variant="outline" onClick={() => { void navigator.share({ text: share.text }).catch(() => undefined); }}>Share…</Button>
          ) : null}
        </div>
        {a.referrals.length ? (
          <ul className="grid gap-2" aria-label="Friends you invited">
            {a.referrals.map((r, i) => (
              <li key={i} className="flex items-start justify-between gap-3 border-t border-border pt-2">
                <span>
                  {r.friend}
                  <span className="block text-xs text-muted-foreground">Joined {dateFmt.format(new Date(r.created_at))}{r.reward ? ` · ${r.reward}` : ""}</span>
                </span>
                <Badge tone={TONE[r.status] ?? "neutral"}>{r.status_label}</Badge>
              </li>
            ))}
          </ul>
        ) : <p className="text-muted-foreground">No friends have joined with your link yet.</p>}
      </CardContent>
    </Card>
  );
}
