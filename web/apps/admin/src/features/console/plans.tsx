"use client";

import { ApiError } from "@platform/api-client/http";
import {
  type Plan,
  useModulesList,
  usePlansCreate,
  usePlansDestroy,
  usePlansList,
  usePlansPartialUpdate,
} from "@platform/api-client/platform";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Field,
  FormField,
  PageHeader,
  Select,
  TD,
  TH,
  THead,
  Table,
} from "@platform/ui";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatMoney } from "@/lib/format";
import { useInvalidatePrefix } from "@/lib/queries";

type Draft = {
  code: string;
  name: string;
  description: string;
  price: string;
  currency: string;
  interval: "month" | "year";
  trial_days: string;
  max_staff: string;
  max_products: string;
  max_storage_mb: string;
  modules: string[];
  is_active: boolean;
  is_public: boolean;
};

const EMPTY: Draft = {
  code: "", name: "", description: "", price: "0", currency: "INR", interval: "month",
  trial_days: "0", max_staff: "", max_products: "", max_storage_mb: "", modules: [],
  is_active: true, is_public: true,
};

function toDraft(p: Plan): Draft {
  return {
    code: p.code, name: p.name, description: p.description ?? "",
    price: ((p.price_minor ?? 0) / 100).toFixed(2), currency: p.currency ?? "INR",
    interval: (p.interval ?? "month") as Draft["interval"], trial_days: String(p.trial_days ?? 0),
    max_staff: p.max_staff == null ? "" : String(p.max_staff),
    max_products: p.max_products == null ? "" : String(p.max_products),
    max_storage_mb: p.max_storage_mb == null ? "" : String(p.max_storage_mb),
    modules: [...(p.modules ?? [])], is_active: p.is_active ?? true, is_public: p.is_public ?? true,
  };
}

const limit = (v: string) => (v.trim() === "" ? null : Math.max(0, parseInt(v, 10) || 0));

function toPayload(d: Draft) {
  return {
    code: d.code, name: d.name, description: d.description,
    price_minor: Math.round(parseFloat(d.price || "0") * 100), currency: d.currency.toUpperCase(),
    interval: d.interval, trial_days: parseInt(d.trial_days, 10) || 0,
    max_staff: limit(d.max_staff), max_products: limit(d.max_products),
    max_storage_mb: limit(d.max_storage_mb), modules: d.modules,
    is_active: d.is_active, is_public: d.is_public,
  };
}

export function PlansPage() {
  const { me } = useSession();
  const plans = usePlansList();
  const [editing, setEditing] = useState<Plan | "new" | null>(null);
  const canCreate = me.permissions.includes("platform.plan.create");
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Plans"
        description="What stores pay for, and which limits and modules they get."
        actions={canCreate ? <Button onClick={() => setEditing("new")}>New plan</Button> : null}
      />
      {editing ? (
        <PlanEditor
          key={editing === "new" ? "new" : editing.id}
          plan={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      ) : null}
      {plans.isError ? <Alert variant="destructive">{plans.error.message}</Alert> : null}
      <Table>
        <THead>
          <tr>
            <TH>Plan</TH>
            <TH>Price</TH>
            <TH>Limits</TH>
            <TH>Modules</TH>
            <TH>Stores</TH>
            <TH />
          </tr>
        </THead>
        <tbody>
          {(plans.data?.data ?? []).map((p) => (
            <tr key={p.id}>
              <TD>
                <div className="font-medium">{p.name}</div>
                <div className="text-xs text-muted-foreground">
                  {p.code} {p.is_active ? null : <Badge>inactive</Badge>}{" "}
                  {p.is_public ? null : <Badge>hidden</Badge>}
                </div>
              </TD>
              <TD>
                {formatMoney(p.price_minor ?? 0, p.currency ?? "INR")} / {p.interval}
                {p.trial_days ? <div className="text-xs text-muted-foreground">{p.trial_days}-day trial</div> : null}
              </TD>
              <TD className="text-xs">
                Staff {p.max_staff ?? "∞"} · Products {p.max_products ?? "∞"} · Storage{" "}
                {p.max_storage_mb == null ? "∞" : `${p.max_storage_mb} MB`}
              </TD>
              <TD>{p.modules?.length ? p.modules.join(", ") : <span className="text-muted-foreground">Core only</span>}</TD>
              <TD>{p.active_subscriptions}</TD>
              <TD className="text-right">
                {me.permissions.includes("platform.plan.edit") ? (
                  <Button size="sm" variant="outline" onClick={() => setEditing(p)}>
                    Edit
                  </Button>
                ) : null}
              </TD>
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function PlanEditor({ plan, onClose }: { plan: Plan | null; onClose: () => void }) {
  const { me } = useSession();
  const invalidate = useInvalidatePrefix();
  const modules = useModulesList();
  const create = usePlansCreate();
  const update = usePlansPartialUpdate();
  const destroy = usePlansDestroy();
  const [d, setD] = useState<Draft>(plan ? toDraft(plan) : EMPTY);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((prev) => ({ ...prev, [k]: v }));
  const err = create.error ?? update.error ?? destroy.error;
  const fields = err instanceof ApiError ? err.fields : {};
  const fe = (k: string) => fields[k]?.join(" ");

  const save = async () => {
    const payload = toPayload(d);
    const op = plan ? update.mutateAsync({ id: plan.id, data: payload }) : create.mutateAsync({ data: payload });
    await op.then(async () => {
      await invalidate("/api/v1/platform/plans");
      onClose();
    }, () => undefined);
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{plan ? `Edit ${plan.name}` : "New plan"}</CardTitle>
      </CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); void save(); }}>
          {err && !Object.keys(fields).length ? <Alert variant="destructive">{err.message}</Alert> : null}
          <div className="grid gap-4 md:grid-cols-3">
            <FormField label="Name" name="name" value={d.name} onChange={(e) => set("name", e.target.value)} error={fe("name")} />
            <FormField label="Code" name="code" value={d.code} onChange={(e) => set("code", e.target.value)} error={fe("code")} hint="Lowercase identifier, e.g. growth" />
            <FormField label="Description" name="description" value={d.description} onChange={(e) => set("description", e.target.value)} />
          </div>
          <div className="grid gap-4 md:grid-cols-4">
            <FormField label="Price" name="price" type="number" min="0" step="0.01" value={d.price} onChange={(e) => set("price", e.target.value)} error={fe("price_minor")} />
            <FormField label="Currency" name="currency" value={d.currency} maxLength={3} onChange={(e) => set("currency", e.target.value.toUpperCase())} error={fe("currency")} />
            <Field label="Billing interval" htmlFor="interval">
              <Select id="interval" value={d.interval} onChange={(e) => set("interval", e.target.value as Draft["interval"])}>
                <option value="month">Monthly</option>
                <option value="year">Yearly</option>
              </Select>
            </Field>
            <FormField label="Trial days" name="trial_days" type="number" min="0" value={d.trial_days} onChange={(e) => set("trial_days", e.target.value)} />
          </div>
          <div className="grid gap-4 md:grid-cols-3">
            <FormField label="Max staff" name="max_staff" type="number" min="0" placeholder="Unlimited" value={d.max_staff} onChange={(e) => set("max_staff", e.target.value)} />
            <FormField label="Max products" name="max_products" type="number" min="0" placeholder="Unlimited" value={d.max_products} onChange={(e) => set("max_products", e.target.value)} />
            <FormField label="Max storage (MB)" name="max_storage_mb" type="number" min="0" placeholder="Unlimited" value={d.max_storage_mb} onChange={(e) => set("max_storage_mb", e.target.value)} />
          </div>
          <fieldset className="grid gap-2">
            <legend className="text-sm font-medium">Included modules (core is always included)</legend>
            {(modules.data?.data ?? []).filter((m) => !m.is_core).map((m) => (
              <label key={m.code} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={d.modules.includes(m.code)}
                  onChange={(e) =>
                    set("modules", e.target.checked ? [...d.modules, m.code] : d.modules.filter((c) => c !== m.code))
                  }
                />
                {m.name} <span className="text-muted-foreground">— {m.description}</span>
              </label>
            ))}
          </fieldset>
          <div className="flex gap-4 text-sm">
            <label className="flex items-center gap-2"><input type="checkbox" checked={d.is_active} onChange={(e) => set("is_active", e.target.checked)} /> Available</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={d.is_public} onChange={(e) => set("is_public", e.target.checked)} /> Public</label>
          </div>
          <div className="flex justify-between">
            <div className="flex gap-2">
              <Button type="submit" disabled={create.isPending || update.isPending}>Save plan</Button>
              <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
            </div>
            {plan && me.permissions.includes("platform.plan.delete") ? (
              <Button
                type="button"
                variant="destructive"
                disabled={destroy.isPending}
                onClick={() =>
                  destroy.mutateAsync({ id: plan.id }).then(async () => {
                    await invalidate("/api/v1/platform/plans");
                    onClose();
                  }, () => undefined)
                }
              >
                Delete
              </Button>
            ) : null}
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
