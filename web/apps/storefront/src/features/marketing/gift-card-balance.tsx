"use client";

import * as storeApi from "@platform/api-client/store";
import { ApiError } from "@platform/api-client/http";
import { Alert, Button } from "@platform/ui";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { AuthCard } from "@/components/auth-card";
import { formatMoney } from "@/features/cart/hooks";
import { balanceErrorText, looksLikeCode } from "@/lib/gift-cards";

const dateFmt = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "long", year: "numeric" });

/** Check a gift card's balance and expiry (the server limits how often). */
export function GiftCardBalance() {
  const [code, setCode] = useState("");
  const [shape, setShape] = useState<string | null>(null);
  const check = useMutation({ mutationFn: async () => (await storeApi.giftCardsBalanceCreate({ code: code.trim() })).data });
  const b = check.data;
  return (
    <AuthCard title="Gift card balance">
      <form className="grid gap-3" onSubmit={(e) => {
        e.preventDefault();
        if (!looksLikeCode(code)) { setShape("Enter the 16-character code from your gift card email."); return; }
        setShape(null);
        check.mutate();
      }}>
        <label className="grid gap-1 text-sm">
          <span>Gift card code</span>
          <input className="rounded-md border border-border px-3 py-2 font-mono uppercase tracking-wider" value={code} autoComplete="off" spellCheck={false}
            placeholder="XXXX-XXXX-XXXX-XXXX" maxLength={24} onChange={(e) => setCode(e.target.value)} />
        </label>
        {shape ? <Alert variant="destructive">{shape}</Alert> : null}
        {check.error ? <Alert variant="destructive">{balanceErrorText(check.error instanceof ApiError ? check.error.status : 0, (check.error as Error).message)}</Alert> : null}
        <Button type="submit" disabled={check.isPending}>{check.isPending ? "Checking…" : "Check balance"}</Button>
      </form>
      {b ? (
        <div className="mt-4 grid gap-1 rounded-md bg-muted p-4 text-sm" role="status" aria-label="Gift card">
          <p>Card ending <span className="font-mono">{b.last4}</span></p>
          <p className="text-2xl font-semibold" data-testid="gift-card-balance">{formatMoney(b.balance, b.currency)}</p>
          {b.problem ? <p className="text-red-700">{b.problem}</p> : <p className="text-muted-foreground">Use it by {dateFmt.format(new Date(`${b.expires_on}T00:00:00`))}.</p>}
        </div>
      ) : null}
    </AuthCard>
  );
}
