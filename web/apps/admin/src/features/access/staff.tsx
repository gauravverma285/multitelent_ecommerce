"use client";

import { ApiError } from "@platform/api-client/http";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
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
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { formatDateTime } from "@/lib/format";

import {
  type OverrideItem,
  SCOPES,
  type Staff,
  useAccessMutations,
  usePermissionCatalog,
  useRoles,
  useStaffList,
  useStaffMember,
} from "./api";

function staffPerm(surface: "console" | "tenant", action: "view" | "create" | "edit" | "delete") {
  return surface === "console" ? `platform.staff.${action}` : `staff.user.${action}`;
}

function errorText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return Object.values(err.fields)[0]?.join(" ") ?? err.message;
  return "Something went wrong.";
}

function StatusBadges({ s }: { s: Staff }) {
  return (
    <span className="flex flex-wrap gap-1">
      <Badge tone={s.status === "active" ? "success" : "neutral"}>{s.status}</Badge>
      {s.invitation_pending ? <Badge tone="warning">invited</Badge> : null}
      {s.mfa_enabled ? <Badge tone="info">2FA</Badge> : null}
    </span>
  );
}

export function StaffPage() {
  const { me, surface } = useSession();
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [inviting, setInviting] = useState(false);
  const list = useStaffList(surface, search, page);
  const data = list.data;
  return (
    <div className="grid gap-6">
      <PageHeader
        title={surface === "console" ? "Platform staff" : "Staff"}
        description="People who can sign in to this admin, and what they can do."
        actions={me.permissions.includes(staffPerm(surface, "create")) ? <Button onClick={() => setInviting(true)}>Invite</Button> : null}
      />
      {inviting ? <InviteForm onClose={() => setInviting(false)} /> : null}
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setPage(1); setSearch(q.trim()); }}>
        <Input aria-label="Search staff" placeholder="Search by email" value={q} onChange={(e) => setQ(e.target.value)} className="max-w-sm" />
        <Button type="submit" variant="outline">Search</Button>
      </form>
      {list.isError ? <Alert variant="destructive">{list.error.message}</Alert> : null}
      {data && data.results.length === 0 ? <EmptyState>No staff found.</EmptyState> : null}
      {data && data.results.length > 0 ? (
        <Table>
          <THead>
            <tr>
              <TH>Person</TH>
              <TH>Roles</TH>
              <TH>Status</TH>
              <TH>Last sign-in</TH>
            </tr>
          </THead>
          <tbody>
            {data.results.map((s) => (
              <tr key={s.id}>
                <TD>
                  <Link className="font-medium hover:underline" href={`/staff/${s.id}`}>
                    {[s.first_name, s.last_name].filter(Boolean).join(" ") || s.email}
                  </Link>
                  <div className="text-xs text-muted-foreground">{s.email}</div>
                </TD>
                <TD>{s.roles.map((r) => r.name).join(", ") || <span className="text-muted-foreground">None</span>}</TD>
                <TD><StatusBadges s={s} /></TD>
                <TD>{formatDateTime(s.last_login)}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
      {data && (data.next || data.previous) ? (
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="outline" disabled={!data.previous} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button size="sm" variant="outline" disabled={!data.next} onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      ) : null}
    </div>
  );
}

function InviteForm({ onClose }: { onClose: () => void }) {
  const { surface } = useSession();
  const roles = useRoles(surface);
  const { invite } = useAccessMutations(surface);
  const [email, setEmail] = useState("");
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [roleIds, setRoleIds] = useState<string[]>([]);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Invite a team member</CardTitle>
        <CardDescription>They receive an email to choose their own password.</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            await invite.mutateAsync({ email, first_name: first, last_name: last, role_ids: roleIds }).then(onClose, () => undefined);
          }}
        >
          {invite.error ? <Alert variant="destructive">{errorText(invite.error)}</Alert> : null}
          <FormField label="Email" name="invite-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          <div className="grid gap-4 md:grid-cols-2">
            <FormField label="First name" name="invite-first" value={first} onChange={(e) => setFirst(e.target.value)} />
            <FormField label="Last name" name="invite-last" value={last} onChange={(e) => setLast(e.target.value)} />
          </div>
          <fieldset className="flex flex-wrap gap-4 text-sm">
            <legend className="mb-1 text-sm font-medium">Roles</legend>
            {(roles.data ?? []).map((r) => (
              <label key={r.id} className="flex items-center gap-2">
                <input type="checkbox" checked={roleIds.includes(r.id)}
                  onChange={(e) => setRoleIds(e.target.checked ? [...roleIds, r.id] : roleIds.filter((x) => x !== r.id))} />
                {r.name}
              </label>
            ))}
          </fieldset>
          <div className="flex gap-2">
            <Button type="submit" disabled={invite.isPending || !email}>Send invitation</Button>
            <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

export function StaffDetail() {
  const { id } = useParams<{ id: string }>();
  const { me, surface } = useSession();
  const router = useRouter();
  const member = useStaffMember(surface, id);
  const mut = useAccessMutations(surface);
  if (member.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (member.isError) return <Alert variant="destructive">{member.error.message}</Alert>;
  const s = member.data;
  const isSelf = s.id === me.user.id;
  const canEdit = me.permissions.includes(staffPerm(surface, "edit")) && !isSelf;
  const err = mut.setStatus.error ?? mut.resend.error ?? mut.remove.error;
  return (
    <div className="grid max-w-3xl gap-6">
      <div>
        <Link href="/staff" className="text-sm text-muted-foreground underline">← All staff</Link>
        <PageHeader title={[s.first_name, s.last_name].filter(Boolean).join(" ") || s.email} description={<span className="flex items-center gap-2">{s.email} <StatusBadges s={s} /></span>} />
      </div>
      {isSelf ? <Alert>This is you. Another administrator must change your access.</Alert> : null}
      {err ? <Alert variant="destructive">{errorText(err)}</Alert> : null}
      {mut.resend.isSuccess ? <Alert variant="success">Invitation sent again.</Alert> : null}
      <RolesCard staff={s} disabled={!canEdit} />
      <OverridesCard staff={s} disabled={!canEdit} />
      {canEdit || me.permissions.includes(staffPerm(surface, "delete")) ? (
        <Card>
          <CardHeader><CardTitle className="text-base">Access</CardTitle></CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {canEdit && s.invitation_pending ? (
              <Button variant="outline" disabled={mut.resend.isPending} onClick={() => mut.resend.mutate(s.id)}>Resend invitation</Button>
            ) : null}
            {canEdit ? (
              s.status === "active" ? (
                <Button variant="destructive" disabled={mut.setStatus.isPending} onClick={() => mut.setStatus.mutate({ id: s.id, status: "disabled" })}>Disable access</Button>
              ) : (
                <Button disabled={mut.setStatus.isPending} onClick={() => mut.setStatus.mutate({ id: s.id, status: "active" })}>Re-enable access</Button>
              )
            ) : null}
            {!isSelf && me.permissions.includes(staffPerm(surface, "delete")) ? (
              <Button variant="ghost" disabled={mut.remove.isPending}
                onClick={() => mut.remove.mutateAsync(s.id).then(() => router.push("/staff"), () => undefined)}>
                Remove
              </Button>
            ) : null}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

function RolesCard({ staff, disabled }: { staff: Staff; disabled: boolean }) {
  const { surface } = useSession();
  const roles = useRoles(surface);
  const { setRoles } = useAccessMutations(surface);
  const [ids, setIds] = useState<string[]>(staff.roles.map((r) => r.id));
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Roles</CardTitle></CardHeader>
      <CardContent className="grid gap-3">
        {setRoles.error ? <Alert variant="destructive">{errorText(setRoles.error)}</Alert> : null}
        <div className="flex flex-wrap gap-4 text-sm">
          {(roles.data ?? []).map((r) => (
            <label key={r.id} className="flex items-center gap-2">
              <input type="checkbox" disabled={disabled} checked={ids.includes(r.id)}
                onChange={(e) => setIds(e.target.checked ? [...ids, r.id] : ids.filter((x) => x !== r.id))} />
              {r.name}
            </label>
          ))}
        </div>
        {!disabled ? (
          <div>
            <Button size="sm" disabled={setRoles.isPending} onClick={() => setRoles.mutate({ id: staff.id, roleIds: ids })}>Save roles</Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function OverridesCard({ staff, disabled }: { staff: Staff; disabled: boolean }) {
  const { surface } = useSession();
  const catalog = usePermissionCatalog(surface);
  const { setOverrides } = useAccessMutations(surface);
  const [rows, setRows] = useState<OverrideItem[]>([...staff.overrides]);
  const [code, setCode] = useState("");
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Permission exceptions</CardTitle>
        <CardDescription>Grant or deny individual permissions on top of roles. A deny always wins.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {setOverrides.error ? <Alert variant="destructive">{errorText(setOverrides.error)}</Alert> : null}
        {rows.length === 0 ? <p className="text-sm text-muted-foreground">No exceptions.</p> : null}
        {rows.map((o, i) => (
          <div key={o.code} className="flex flex-wrap items-center gap-2 text-sm">
            <code className="min-w-48">{o.code}</code>
            <Select aria-label={`Effect for ${o.code}`} className="h-8 w-28" disabled={disabled} value={o.effect}
              onChange={(e) => setRows(rows.map((r, j) => (j === i ? { ...r, effect: e.target.value as "grant" | "deny" } : r)))}>
              <option value="grant">Grant</option>
              <option value="deny">Deny</option>
            </Select>
            {o.effect === "grant" ? (
              <Select aria-label={`Scope for ${o.code}`} className="h-8 w-28" disabled={disabled} value={o.data_scope ?? "all"}
                onChange={(e) => setRows(rows.map((r, j) => (j === i ? { ...r, data_scope: e.target.value as OverrideItem["data_scope"] } : r)))}>
                {SCOPES.map((sc) => <option key={sc.value} value={sc.value}>{sc.label}</option>)}
              </Select>
            ) : null}
            {!disabled ? (
              <Button size="sm" variant="ghost" onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</Button>
            ) : null}
          </div>
        ))}
        {!disabled ? (
          <div className="flex flex-wrap items-center gap-2">
            <Select aria-label="Add permission exception" className="w-80" value={code} onChange={(e) => setCode(e.target.value)}>
              <option value="">Add a permission…</option>
              {(catalog.data ?? []).filter((p) => !rows.some((r) => r.code === p.code)).map((p) => (
                <option key={p.code} value={p.code}>{p.code}</option>
              ))}
            </Select>
            <Button size="sm" variant="outline" disabled={!code}
              onClick={() => { setRows([...rows, { code, effect: "deny", data_scope: "all" }]); setCode(""); }}>
              Add
            </Button>
            <Button size="sm" disabled={setOverrides.isPending}
              onClick={() => setOverrides.mutate({ id: staff.id, overrides: rows.map((r) => ({ code: r.code, effect: r.effect, data_scope: r.data_scope ?? "all" })) })}>
              Save exceptions
            </Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
