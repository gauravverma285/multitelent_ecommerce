"use client";

import * as storeApi from "@platform/api-client/store";
import { ApiError } from "@platform/api-client/http";
import { Alert, Card, CardContent, CardHeader, CardTitle } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

const KEY = ["/api/v1/store/account/marketing"];

/** Account page: offers by email and on WhatsApp (separate from order updates). Shown only
 * when the store sends offers. Each change is recorded with the time. */
export function OffersCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: KEY, queryFn: async ({ signal }) => (await storeApi.accountMarketingRetrieve({ signal })).data });
  const [number, setNumber] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async (body: storeApi.PatchedMarketingPreferencesWriteRequest) => (await storeApi.accountMarketingPartialUpdate(body)).data,
    onSuccess: (d) => { setNumber(null); qc.setQueryData(KEY, d); },
  });
  const d = q.data;
  if (!d?.available) return null;
  const error = save.error instanceof ApiError ? (save.error.fields.whatsapp_number?.join(" ") ?? save.error.message) : save.error ? "Could not save." : null;
  return (
    <Card>
      <CardHeader><CardTitle>Offers</CardTitle></CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <p className="text-muted-foreground">News and offers from us. Order emails and updates are not affected.</p>
        {error ? <Alert variant="destructive">{error}</Alert> : null}
        <label className="flex items-start gap-2">
          <input type="checkbox" name="offers_email" className="mt-1" checked={d.email} disabled={save.isPending}
            onChange={(e) => save.mutate({ email: e.target.checked })} />
          <span>Email me offers <span className="block text-xs text-muted-foreground">To {d.email_address}</span></span>
        </label>
        {d.whatsapp_offered ? (
          <div className="grid gap-2">
            <label className="flex items-start gap-2">
              <input type="checkbox" name="offers_whatsapp" className="mt-1" checked={d.whatsapp} disabled={save.isPending}
                onChange={(e) => save.mutate({ whatsapp: e.target.checked, whatsapp_number: number ?? d.whatsapp_number })} />
              <span>WhatsApp me offers <span className="block text-xs text-muted-foreground">Reply STOP to any message to stop them.</span></span>
            </label>
            <label className="grid gap-1">
              <span>WhatsApp number</span>
              <input name="offers_whatsapp_number" inputMode="tel" autoComplete="tel" className="rounded-md border border-border px-3 py-2"
                value={number ?? d.whatsapp_number} onChange={(e) => setNumber(e.target.value)} />
            </label>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
