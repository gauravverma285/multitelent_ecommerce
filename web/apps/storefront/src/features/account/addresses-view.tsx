"use client";

import {
  type Address,
  type AddressWriteRequest,
  accountAddressesCreate,
  accountAddressesDestroy,
  accountAddressesList,
  accountAddressesPartialUpdate,
  geoIndianStatesRetrieve,
} from "@platform/api-client/store";
import { ApiError } from "@platform/api-client/http";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { useCustomer } from "@/features/auth/hooks";

const KEY = ["/api/v1/store/account/addresses"];

const EMPTY: AddressWriteRequest = {
  label: "", full_name: "", phone: "", line1: "", line2: "", landmark: "", city: "", state: "",
  postal_code: "", country: "IN",
};

export function AddressesView() {
  const { customer, isLoading, signedOut } = useCustomer();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: KEY, queryFn: async ({ signal }) => (await accountAddressesList({ signal })).data, enabled: Boolean(customer) });
  const [editing, setEditing] = useState<Address | "new" | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: KEY });
  const remove = useMutation({ mutationFn: (id: string) => accountAddressesDestroy(id), onSuccess: refresh });
  const makeDefault = useMutation({
    mutationFn: (id: string) => accountAddressesPartialUpdate(id, { is_default_shipping: true, is_default_billing: true }),
    onSuccess: refresh,
  });
  if (isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (signedOut || !customer) {
    return <p><Link className="underline" href="/login?next=/account/addresses">Sign in</Link> to manage your addresses.</p>;
  }
  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold tracking-tight">Addresses</h1>
        <button type="button" className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground" onClick={() => setEditing("new")}>
          Add address
        </button>
      </div>
      {editing ? <AddressForm key={editing === "new" ? "new" : editing.id} address={editing === "new" ? null : editing} onDone={() => { setEditing(null); void refresh(); }} /> : null}
      {list.isSuccess && list.data.length === 0 && !editing ? <p className="text-muted-foreground">No saved addresses yet.</p> : null}
      <ul className="grid gap-3 md:grid-cols-2" aria-label="Saved addresses">
        {(list.data ?? []).map((a) => (
          <li key={a.id} className="grid gap-1 rounded-lg border border-border p-4 text-sm">
            <p className="font-medium">
              {a.full_name}{a.label ? <span className="text-muted-foreground"> · {a.label}</span> : null}
              {a.is_default_shipping ? <span className="ml-2 rounded-full bg-muted px-2 py-0.5 text-xs">Default</span> : null}
            </p>
            <p>{[a.line1, a.line2, a.landmark].filter(Boolean).join(", ")}</p>
            <p>{a.city}, {a.state} {a.postal_code}{a.country !== "IN" ? `, ${a.country}` : ""}</p>
            <p className="text-muted-foreground">{a.phone}</p>
            <div className="mt-2 flex gap-3">
              <button type="button" className="underline" onClick={() => setEditing(a)} aria-label={`Edit address of ${a.full_name}`}>Edit</button>
              {!a.is_default_shipping ? <button type="button" className="underline" onClick={() => makeDefault.mutate(a.id)}>Make default</button> : null}
              <button type="button" className="underline" onClick={() => { if (window.confirm("Delete this address?")) remove.mutate(a.id); }}>Delete</button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function AddressForm({ address, onDone }: { address: Address | null; onDone: () => void }) {
  const [v, setV] = useState<AddressWriteRequest>(address ? { ...EMPTY, ...address } : EMPTY);
  const states = useQuery({ queryKey: ["indian-states"], queryFn: async ({ signal }) => (await geoIndianStatesRetrieve({ signal })).data.states, staleTime: Infinity });
  const save = useMutation({
    mutationFn: async (body: AddressWriteRequest) => (address ? accountAddressesPartialUpdate(address.id, body) : accountAddressesCreate(body)),
    onSuccess: onDone,
  });
  const fieldErrors = save.error instanceof ApiError ? save.error.fields : {};
  const field = (k: keyof AddressWriteRequest, label: string, props: Record<string, unknown> = {}) => (
    <label className="grid gap-1 text-sm">
      <span>{label}</span>
      <input className="rounded-md border border-border px-3 py-2" value={String(v[k] ?? "")} aria-invalid={fieldErrors[k] ? true : undefined}
        onChange={(e) => setV((s) => ({ ...s, [k]: e.target.value }))} {...props} />
      {fieldErrors[k] ? <span className="text-xs text-red-700">{fieldErrors[k]!.join(" ")}</span> : null}
    </label>
  );
  const india = (v.country ?? "IN").toUpperCase() === "IN";
  return (
    <form className="grid gap-4 rounded-lg border border-border p-5" onSubmit={(e) => { e.preventDefault(); save.mutate(v); }}>
      <h2 className="text-lg font-semibold">{address ? "Edit address" : "New address"}</h2>
      {save.error && !Object.keys(fieldErrors).length ? <p role="alert" className="text-sm text-red-700">{save.error.message}</p> : null}
      <div className="grid gap-4 md:grid-cols-2">
        {field("full_name", "Full name", { autoComplete: "name" })}
        {field("phone", india ? "Mobile number" : "Phone", { autoComplete: "tel", inputMode: "tel" })}
        {field("line1", "House / flat, street", { autoComplete: "address-line1" })}
        {field("line2", "Area, locality (optional)", { autoComplete: "address-line2" })}
        {field("landmark", "Landmark (optional)")}
        {field("city", "City", { autoComplete: "address-level2" })}
        {india ? (
          <label className="grid gap-1 text-sm">
            <span>State</span>
            <select className="rounded-md border border-border px-3 py-2" value={v.state ?? ""} aria-invalid={fieldErrors.state ? true : undefined}
              onChange={(e) => setV((s) => ({ ...s, state: e.target.value }))}>
              <option value="">Choose…</option>
              {(states.data ?? []).map((st) => <option key={st} value={st}>{st}</option>)}
            </select>
            {fieldErrors.state ? <span className="text-xs text-red-700">{fieldErrors.state.join(" ")}</span> : null}
          </label>
        ) : field("state", "State / region")}
        {field("postal_code", india ? "PIN code" : "Postal code", { autoComplete: "postal-code", inputMode: india ? "numeric" : "text" })}
        {field("country", "Country code", { maxLength: 2 })}
        {field("label", "Label (Home, Work…)")}
      </div>
      <div className="flex gap-3">
        <button type="submit" disabled={save.isPending} className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground">Save address</button>
        <button type="button" className="text-sm underline" onClick={onDone}>Cancel</button>
      </div>
    </form>
  );
}
