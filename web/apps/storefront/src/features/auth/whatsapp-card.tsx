"use client";

import * as storeApi from "@platform/api-client/store";
import { ApiError } from "@platform/api-client/http";
import { Alert, Button, Card, CardContent, CardHeader, CardTitle } from "@platform/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

const KEY = ["/api/v1/store/account/whatsapp"];

/** Order updates on WhatsApp: shown only when the store sends them. Off until the customer
 * turns it on; a reply of STOP on WhatsApp turns it off too. */
export function WhatsAppCard() {
  const qc = useQueryClient();
  const choice = useQuery({ queryKey: KEY, queryFn: async ({ signal }) => (await storeApi.accountWhatsappRetrieve({ signal })).data });
  const [phone, setPhone] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async (opted_in: boolean) => (await storeApi.accountWhatsappPartialUpdate({ opted_in, phone: phone ?? choice.data?.phone ?? "" })).data,
    onSuccess: (d) => { setPhone(null); qc.setQueryData(KEY, d); },
  });
  const c = choice.data;
  if (!c?.offered) return null;
  const error = save.error instanceof ApiError ? (save.error.fields.phone?.join(" ") ?? save.error.message) : save.error ? "Could not save." : null;
  return (
    <Card>
      <CardHeader><CardTitle>Order updates on WhatsApp</CardTitle></CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <p>{c.opted_in ? `On: updates about your orders go to ${c.phone}.` : "Off. Turn it on to get updates about your orders on WhatsApp."}</p>
        {error ? <Alert variant="destructive">{error}</Alert> : null}
        <label className="grid gap-1">
          <span>WhatsApp number</span>
          <input name="whatsapp_phone" inputMode="tel" autoComplete="tel" className="rounded-md border border-border px-3 py-2"
            value={phone ?? c.phone} onChange={(e) => setPhone(e.target.value)} />
        </label>
        <div className="flex gap-2">
          {c.opted_in ? (
            <>
              {phone !== null && phone !== c.phone ? <Button disabled={save.isPending} onClick={() => save.mutate(true)}>Use this number</Button> : null}
              <Button variant="outline" disabled={save.isPending} onClick={() => save.mutate(false)}>Turn off WhatsApp updates</Button>
            </>
          ) : (
            <Button disabled={save.isPending} onClick={() => save.mutate(true)}>Turn on WhatsApp updates</Button>
          )}
        </div>
        <p className="text-xs text-muted-foreground">You can also reply STOP to any of our WhatsApp messages.</p>
      </CardContent>
    </Card>
  );
}
