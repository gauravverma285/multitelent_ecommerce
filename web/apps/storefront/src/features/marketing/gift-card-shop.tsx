"use client";

import { ApiError } from "@platform/api-client/http";
import * as storeApi from "@platform/api-client/store";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useCustomer } from "@/features/auth/hooks";
import { ORDERS_KEY, apiErrorText, formatMoney } from "@/features/cart/hooks";
import { paySimulated, payWithRazorpay } from "@/features/cart/payment";
import { useStore } from "@/features/store/store-context";
import { purchaseProblem } from "@/lib/gift-cards";

const today = () => new Date().toLocaleDateString("en-CA");

/** Buy a gift card for someone: paid online, emailed to them now or on a date. */
export function GiftCardShop() {
  const store = useStore();
  const currency = store.tenant.currency;
  const router = useRouter();
  const qc = useQueryClient();
  const { customer, isLoading } = useCustomer();
  const shop = useQuery({
    queryKey: ["/api/v1/store/gift-cards"],
    queryFn: async ({ signal }) => (await storeApi.giftCardsRetrieve({ signal })).data,
  });
  const [preset, setPreset] = useState<string | null>(null);
  const [custom, setCustom] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [from, setFrom] = useState("");
  const [message, setMessage] = useState("");
  const [sendOn, setSendOn] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [payError, setPayError] = useState<string | null>(null);

  const s = shop.data;
  const amount = preset ?? custom.trim();
  const buy = useMutation({
    mutationFn: async () => (await storeApi.giftCardsPurchaseCreate({
      amount, recipient_name: name.trim(), recipient_email: email.trim(),
      ...(from.trim() ? { sender_name: from.trim() } : {}),
      ...(message.trim() ? { message: message.trim() } : {}),
      ...(sendOn && sendOn > today() ? { send_on: sendOn } : {}),
    })).data,
    onSuccess: async (res) => {
      const number = res.order.number;
      void qc.invalidateQueries({ queryKey: ORDERS_KEY });
      try {
        if (res.payment?.simulated) await paySimulated(number);
        else if (res.payment) await payWithRazorpay(number, res.payment, { storeName: store.branding.store_name, email: customer?.email, name: customer?.first_name });
      } catch (err) {
        setPayError(err instanceof Error ? err.message : "Payment was not completed.");
        router.push(`/account/orders/${number}?payment=pending`);
        return;
      }
      router.push(`/account/orders/${number}?placed=1`);
    },
  });

  if (shop.isPending || isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (!s?.available) return <p>This store does not sell gift cards online.</p>;
  const fields = buy.error instanceof ApiError ? buy.error.fields : {};

  return (
    <div className="mx-auto grid max-w-xl gap-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Gift cards</h1>
        <p className="text-sm text-muted-foreground">
          Emailed to the person you choose, with your message. It can be used for {s.validity_months} months.{" "}
          <Link className="underline" href="/gift-cards/balance">Check a card&apos;s balance</Link>
        </p>
      </div>
      {!customer ? (
        <p><Link className="underline" href="/login?next=/gift-cards">Sign in</Link> to buy a gift card.</p>
      ) : (
        <form className="grid gap-4" aria-label="Buy a gift card" onSubmit={(e) => {
          e.preventDefault(); setPayError(null);
          const p = purchaseProblem({ amount, name, email, sendOn }, s, today());
          setProblem(p);
          if (!p) buy.mutate();
        }}>
          <fieldset className="grid gap-2">
            <legend className="mb-1 font-medium">Amount</legend>
            <div className="flex flex-wrap gap-2">
              {s.preset_amounts.map((a) => (
                <label key={a} className={`cursor-pointer rounded-md border px-4 py-2 text-sm ${preset === a ? "border-primary bg-primary text-primary-foreground" : "border-border"}`}>
                  <input type="radio" name="amount" className="sr-only" checked={preset === a} onChange={() => { setPreset(a); setCustom(""); }} />
                  {formatMoney(a, currency)}
                </label>
              ))}
            </div>
            {s.allow_custom ? (
              <label className="grid gap-1 text-sm">
                <span>Or another amount (₹{Number(s.custom_min).toLocaleString("en-IN")} to ₹{Number(s.custom_max).toLocaleString("en-IN")})</span>
                <input inputMode="decimal" className="rounded-md border border-border px-3 py-2" value={custom}
                  onChange={(e) => { setCustom(e.target.value); setPreset(null); }} />
              </label>
            ) : null}
            {fields.amount ? <p role="alert" className="text-sm text-red-700">{fields.amount.join(" ")}</p> : null}
          </fieldset>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="grid gap-1 text-sm"><span>Recipient&apos;s name</span>
              <input className="rounded-md border border-border px-3 py-2" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></label>
            <label className="grid gap-1 text-sm"><span>Recipient&apos;s email</span>
              <input type="email" className="rounded-md border border-border px-3 py-2" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
            <label className="grid gap-1 text-sm"><span>From</span>
              <input className="rounded-md border border-border px-3 py-2" maxLength={120} placeholder={customer.first_name} value={from} onChange={(e) => setFrom(e.target.value)} /></label>
            <label className="grid gap-1 text-sm"><span>Send on (optional)</span>
              <input type="date" min={today()} className="rounded-md border border-border px-3 py-2" value={sendOn} onChange={(e) => setSendOn(e.target.value)} /></label>
          </div>
          <label className="grid gap-1 text-sm"><span>Message (optional)</span>
            <textarea maxLength={500} rows={3} className="rounded-md border border-border px-3 py-2" value={message} onChange={(e) => setMessage(e.target.value)} /></label>
          {problem ? <p role="alert" className="text-sm text-red-700">{problem}</p> : null}
          {buy.error && !fields.amount ? <p role="alert" className="text-sm text-red-700">{apiErrorText(buy.error)}</p> : null}
          {payError ? <p role="alert" className="text-sm text-red-700">{payError}</p> : null}
          <p className="text-xs text-muted-foreground">Paid online. You get an email when the card has been sent. Gift cards cannot be paid with cash on delivery or another gift card.</p>
          <button type="submit" disabled={buy.isPending} className="rounded-md bg-primary px-4 py-2.5 font-medium text-primary-foreground disabled:opacity-50">
            {buy.isPending ? "Please wait…" : amount && Number(amount) > 0 ? `Pay ${formatMoney(amount, currency)}` : "Choose an amount"}
          </button>
        </form>
      )}
    </div>
  );
}
