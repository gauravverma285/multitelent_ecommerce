"use client";

import { ApiError } from "@platform/api-client/http";
import {
  type Domain,
  type Tenant,
  usePlansList,
  useTenantsDomainsCreate,
  useTenantsDomainsDestroy,
  useTenantsDomainsList,
  useTenantsDomainsMakePrimaryCreate,
  useTenantsDomainsVerifyCreate,
  useTenantsPartialUpdate,
  useTenantsRetrieve,
  useTenantsStatusCreate,
  useTenantsSubscriptionCancelCreate,
  useTenantsSubscriptionCreate,
  useTenantsUsageList,
} from "@platform/api-client/platform";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Field,
  FormField,
  Input,
  PageHeader,
  Select,
  TD,
  TH,
  THead,
  Table,
} from "@platform/ui";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { STATUS_TONE, formatDate, formatDateTime } from "@/lib/format";
import { useInvalidatePrefix } from "@/lib/queries";

const PREFIX = "/api/v1/platform/tenants";

function errorText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const field = Object.values(err.fields)[0];
    return field ? field.join(" ") : err.message;
  }
  return "Something went wrong.";
}

export function TenantDetail() {
  const { id } = useParams<{ id: string }>();
  const tenant = useTenantsRetrieve(id);
  if (tenant.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (tenant.isError) return <Alert variant="destructive">{tenant.error.message}</Alert>;
  const t = tenant.data.data;
  return (
    <div className="grid gap-6">
      <div>
        <Link href="/tenants" className="text-sm text-muted-foreground underline">
          ← All stores
        </Link>
        <PageHeader
          title={t.name}
          description={
            <span className="flex items-center gap-2">
              {t.primary_domain} <Badge tone={STATUS_TONE[t.status] ?? "neutral"}>{t.status}</Badge>
            </span>
          }
        />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <ProfileCard tenant={t} />
        <StatusCard tenant={t} />
        <SubscriptionCard tenant={t} />
        <UsageCard id={t.id} />
      </div>
      <DomainsCard id={t.id} />
    </div>
  );
}

function ProfileCard({ tenant }: { tenant: Tenant }) {
  const { me } = useSession();
  const invalidate = useInvalidatePrefix();
  const update = useTenantsPartialUpdate();
  const [name, setName] = useState(tenant.name);
  const [currency, setCurrency] = useState(tenant.default_currency ?? "INR");
  const [tz, setTz] = useState(tenant.timezone ?? "");
  const canEdit = me.permissions.includes("platform.tenant.edit");
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Profile</CardTitle>
        <CardDescription>Created {formatDate(tenant.created_at)}</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-3"
          onSubmit={async (e) => {
            e.preventDefault();
            await update
              .mutateAsync({ id: tenant.id, data: { name, default_currency: currency, timezone: tz } })
              .then(() => invalidate(PREFIX), () => undefined);
          }}
        >
          {update.error ? <Alert variant="destructive">{errorText(update.error)}</Alert> : null}
          {update.isSuccess ? <Alert variant="success">Saved.</Alert> : null}
          <FormField label="Name" name="name" value={name} onChange={(e) => setName(e.target.value)} disabled={!canEdit} />
          <div className="grid grid-cols-2 gap-3">
            <FormField label="Currency" name="currency" value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} disabled={!canEdit} maxLength={3} />
            <FormField label="Time zone" name="timezone" value={tz} onChange={(e) => setTz(e.target.value)} disabled={!canEdit} />
          </div>
          {canEdit ? (
            <Button type="submit" variant="outline" disabled={update.isPending}>
              Save profile
            </Button>
          ) : null}
        </form>
      </CardContent>
    </Card>
  );
}

function StatusCard({ tenant }: { tenant: Tenant }) {
  const { me } = useSession();
  const invalidate = useInvalidatePrefix();
  const change = useTenantsStatusCreate();
  const [reason, setReason] = useState("");
  if (!me.permissions.includes("platform.tenant.manage_settings")) return null;
  const go = (status: "active" | "suspended" | "deactivated") =>
    change
      .mutateAsync({ id: tenant.id, data: { status, reason } })
      .then(() => invalidate(PREFIX), () => undefined);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Status</CardTitle>
        <CardDescription>
          Suspended or deactivated stores are offline for staff and customers immediately.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {change.error ? <Alert variant="destructive">{errorText(change.error)}</Alert> : null}
        <FormField label="Reason (recorded in the audit log)" name="reason" value={reason} onChange={(e) => setReason(e.target.value)} />
        <div className="flex flex-wrap gap-2">
          {tenant.status !== "active" ? (
            <Button onClick={() => go("active")} disabled={change.isPending}>
              Activate
            </Button>
          ) : null}
          {tenant.status !== "suspended" ? (
            <Button variant="destructive" onClick={() => go("suspended")} disabled={change.isPending}>
              Suspend
            </Button>
          ) : null}
          {tenant.status !== "deactivated" ? (
            <Button variant="outline" onClick={() => go("deactivated")} disabled={change.isPending}>
              Deactivate
            </Button>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}

function SubscriptionCard({ tenant }: { tenant: Tenant }) {
  const { me } = useSession();
  const invalidate = useInvalidatePrefix();
  const plans = usePlansList();
  const assign = useTenantsSubscriptionCreate();
  const cancel = useTenantsSubscriptionCancelCreate();
  const [planCode, setPlanCode] = useState("");
  const sub = tenant.subscription;
  const canEdit = me.permissions.includes("platform.subscription.edit");
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Subscription</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {assign.error || cancel.error ? (
          <Alert variant="destructive">{errorText(assign.error ?? cancel.error)}</Alert>
        ) : null}
        {sub ? (
          <dl className="grid grid-cols-2 gap-1">
            <dt className="text-muted-foreground">Plan</dt>
            <dd>{sub.plan_name}</dd>
            <dt className="text-muted-foreground">Status</dt>
            <dd>
              <Badge tone={STATUS_TONE[sub.status] ?? "neutral"}>{sub.status}</Badge>
              {sub.cancel_at_period_end ? " · ends at period end" : ""}
            </dd>
            {sub.trial_ends_at ? (
              <>
                <dt className="text-muted-foreground">Trial ends</dt>
                <dd>{formatDate(sub.trial_ends_at)}</dd>
              </>
            ) : null}
            <dt className="text-muted-foreground">Current period</dt>
            <dd>
              {formatDate(sub.current_period_start)} – {formatDate(sub.current_period_end)}
            </dd>
          </dl>
        ) : (
          <p className="text-muted-foreground">No subscription. Only core features are available.</p>
        )}
        {canEdit ? (
          <div className="flex flex-wrap items-end gap-2">
            <Field label={sub ? "Change plan" : "Assign plan"} htmlFor="assign-plan">
              <Select id="assign-plan" value={planCode} onChange={(e) => setPlanCode(e.target.value)} className="w-56">
                <option value="">Choose a plan</option>
                {(plans.data?.data ?? [])
                  .filter((p) => p.is_active)
                  .map((p) => (
                    <option key={p.id} value={p.code}>
                      {p.name}
                    </option>
                  ))}
              </Select>
            </Field>
            <Button
              disabled={!planCode || assign.isPending}
              onClick={() =>
                assign
                  .mutateAsync({ id: tenant.id, data: { plan_code: planCode, with_trial: true } })
                  .then(() => invalidate(PREFIX), () => undefined)
              }
            >
              Apply
            </Button>
            {sub && !sub.cancel_at_period_end ? (
              <Button
                variant="outline"
                disabled={cancel.isPending}
                onClick={() =>
                  cancel
                    .mutateAsync({ id: tenant.id, data: { at_period_end: true } })
                    .then(() => invalidate(PREFIX), () => undefined)
                }
              >
                Cancel at period end
              </Button>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function UsageCard({ id }: { id: string }) {
  const usage = useTenantsUsageList(id);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Usage</CardTitle>
        <CardDescription>Compared with the plan limits.</CardDescription>
      </CardHeader>
      <CardContent>
        {usage.isError ? <Alert variant="destructive">{usage.error.message}</Alert> : null}
        <ul className="grid gap-2 text-sm">
          {(usage.data?.data ?? []).map((u) => (
            <li key={u.resource} className="flex justify-between">
              <span className="capitalize">{u.resource.replace("_mb", " (MB)").replace("_", " ")}</span>
              <span className={u.exceeded ? "font-medium text-destructive" : "tabular-nums"}>
                {u.used} / {u.limit ?? "∞"}
              </span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

function DomainsCard({ id }: { id: string }) {
  const { me } = useSession();
  const canEdit = me.permissions.includes("platform.tenant.edit");
  const invalidate = useInvalidatePrefix();
  const domains = useTenantsDomainsList(id);
  const add = useTenantsDomainsCreate();
  const verify = useTenantsDomainsVerifyCreate();
  const primary = useTenantsDomainsMakePrimaryCreate();
  const remove = useTenantsDomainsDestroy();
  const [domain, setDomain] = useState("");
  const refresh = () => invalidate(PREFIX);
  const err = add.error ?? verify.error ?? primary.error ?? remove.error;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Domains</CardTitle>
        <CardDescription>
          Custom domains are served after the DNS TXT record is verified and traffic is pointed at the
          platform.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {err ? <Alert variant="destructive">{errorText(err)}</Alert> : null}
        <Table>
          <THead>
            <tr>
              <TH>Domain</TH>
              <TH>Status</TH>
              <TH>Checked</TH>
              <TH className="text-right">Actions</TH>
            </tr>
          </THead>
          <tbody>
            {(domains.data?.data ?? []).map((d: Domain) => (
              <tr key={d.id}>
                <TD>
                  <div className="font-medium">
                    {d.domain} {d.is_primary ? <Badge tone="info">primary</Badge> : null}
                  </div>
                  {d.verification_record ? (
                    <div className="mt-1 text-xs text-muted-foreground">
                      Add a {d.verification_record.type} record{" "}
                      <code className="select-all">{d.verification_record.name}</code> with value{" "}
                      <code className="select-all">{d.verification_record.value}</code>
                    </div>
                  ) : null}
                </TD>
                <TD>
                  <Badge tone={STATUS_TONE[d.verification_status] ?? "neutral"}>{d.verification_status}</Badge>
                </TD>
                <TD>{formatDateTime(d.last_checked_at)}</TD>
                <TD className="text-right">
                  {canEdit ? (
                    <div className="flex justify-end gap-2">
                      {d.verification_status !== "verified" ? (
                        <Button size="sm" variant="outline" disabled={verify.isPending}
                          onClick={() => verify.mutateAsync({ id, domainId: d.id }).then(refresh, () => undefined)}>
                          Verify
                        </Button>
                      ) : null}
                      {d.verification_status === "verified" && !d.is_primary ? (
                        <Button size="sm" variant="outline" disabled={primary.isPending}
                          onClick={() => primary.mutateAsync({ id, domainId: d.id }).then(refresh, () => undefined)}>
                          Make primary
                        </Button>
                      ) : null}
                      {d.kind === "custom" && !d.is_primary ? (
                        <Button size="sm" variant="ghost" disabled={remove.isPending}
                          onClick={() => remove.mutateAsync({ id, domainId: d.id }).then(refresh, () => undefined)}>
                          Remove
                        </Button>
                      ) : null}
                    </div>
                  ) : null}
                </TD>
              </tr>
            ))}
          </tbody>
        </Table>
        {canEdit ? (
          <form
            className="flex gap-2"
            onSubmit={async (e) => {
              e.preventDefault();
              await add.mutateAsync({ id, data: { domain } }).then(() => {
                setDomain("");
                return refresh();
              }, () => undefined);
            }}
          >
            <Input aria-label="Custom domain" placeholder="shop.example.com" value={domain} onChange={(e) => setDomain(e.target.value)} className="max-w-sm" />
            <Button type="submit" disabled={!domain || add.isPending}>
              Add domain
            </Button>
          </form>
        ) : null}
      </CardContent>
    </Card>
  );
}
