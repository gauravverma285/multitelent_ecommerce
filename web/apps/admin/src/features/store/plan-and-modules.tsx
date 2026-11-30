"use client";

import {
  useAnnouncementsList,
  useModulesList,
  useModulesPartialUpdate,
  useSubscriptionRetrieve,
} from "@platform/api-client/admin";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  PageHeader,
} from "@platform/ui";

import { useSession } from "@/features/auth/require-session";
import { STATUS_TONE, formatDate } from "@/lib/format";
import { useInvalidatePrefix } from "@/lib/queries";

export function StorePlan() {
  const sub = useSubscriptionRetrieve();
  if (sub.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (sub.isError) return <Alert variant="destructive">{sub.error.message}</Alert>;
  const s = sub.data.data;
  return (
    <div className="grid max-w-3xl gap-6">
      <PageHeader title="Plan & usage" description="To change plan, contact platform support." />
      <Card>
        <CardHeader>
          <CardTitle className="text-base">
            {s.plan_name ?? "No plan"}{" "}
            {s.status ? <Badge tone={STATUS_TONE[s.status] ?? "neutral"}>{s.status}</Badge> : null}
          </CardTitle>
          <CardDescription>
            {s.trial_ends_at ? `Trial ends ${formatDate(s.trial_ends_at)}. ` : ""}
            {s.current_period_end
              ? `${s.cancel_at_period_end ? "Ends" : "Renews"} ${formatDate(s.current_period_end)}.`
              : "Only core features are available without a plan."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <ul className="grid gap-3">
            {s.usage.map((u) => {
              const pct = u.limit ? Math.min(100, Math.round((u.used / u.limit) * 100)) : 0;
              return (
                <li key={u.resource} className="grid gap-1 text-sm">
                  <div className="flex justify-between">
                    <span className="capitalize">{u.resource.replace("_mb", " (MB)").replace("_", " ")}</span>
                    <span className={u.exceeded ? "font-medium text-destructive" : "tabular-nums"}>
                      {u.used} / {u.limit ?? "unlimited"}
                    </span>
                  </div>
                  {u.limit ? (
                    <div className="h-2 rounded-full bg-muted" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label={`${u.resource} usage`}>
                      <div className={`h-2 rounded-full ${u.exceeded ? "bg-destructive" : "bg-primary"}`} style={{ width: `${pct}%` }} />
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}

export function StoreModules() {
  const { me } = useSession();
  const modules = useModulesList();
  const toggle = useModulesPartialUpdate();
  const invalidate = useInvalidatePrefix();
  const canManage = me.permissions.includes("tenant.module.manage_settings");
  return (
    <div className="grid max-w-3xl gap-6">
      <PageHeader title="Modules" description="Optional features for your store. Your plan decides which are available." />
      {toggle.error ? <Alert variant="destructive">{toggle.error.message}</Alert> : null}
      {modules.isError ? <Alert variant="destructive">{modules.error.message}</Alert> : null}
      {(modules.data?.data ?? []).map((m) => (
        <Card key={m.code}>
          <CardContent className="flex items-center justify-between gap-4 pt-6">
            <div>
              <div className="font-medium">
                {m.name}{" "}
                {m.is_core ? <Badge>always on</Badge> : m.enabled ? <Badge tone="success">on</Badge> : <Badge>off</Badge>}{" "}
                {!m.entitled ? <Badge tone="warning">not in your plan</Badge> : null}
              </div>
              <p className="text-sm text-muted-foreground">{m.description}</p>
            </div>
            {canManage && !m.is_core ? (
              <Button
                variant={m.enabled ? "outline" : "default"}
                aria-label={`${m.enabled ? "Turn off" : "Turn on"} ${m.name}`}
                disabled={toggle.isPending || (!m.entitled && !m.enabled)}
                onClick={() =>
                  toggle
                    .mutateAsync({ code: m.code, data: { enabled: !m.enabled } })
                    .then(() => invalidate("/api/v1/admin"), () => undefined)
                }
              >
                {m.enabled ? "Turn off" : "Turn on"}
              </Button>
            ) : null}
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

/** Platform announcements for this store, shown above every admin page. */
export function AnnouncementsBanner() {
  const list = useAnnouncementsList({ query: { staleTime: 5 * 60_000 } });
  const items = list.data?.data ?? [];
  if (!items.length) return null;
  return (
    <div className="grid gap-2 border-b border-border px-6 py-3">
      {items.map((a) => (
        <Alert key={a.id} variant={a.severity === "critical" ? "destructive" : "default"}>
          <span className="font-medium">{a.title}</span> — <span className="whitespace-pre-line">{a.body}</span>
        </Alert>
      ))}
    </div>
  );
}
