"use client";

import { ApiError } from "@platform/api-client/http";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  FormField,
  PageHeader,
  Select,
} from "@platform/ui";
import { useMemo, useState } from "react";

import { useSession } from "@/features/auth/require-session";

import {
  type PermissionItem,
  type Role,
  SCOPES,
  useAccessMutations,
  usePermissionCatalog,
  useRoles,
} from "./api";

type Scope = (typeof SCOPES)[number]["value"];

function perm(surface: "console" | "tenant", action: "view" | "create" | "edit" | "delete") {
  return surface === "console" ? `platform.role.${action}` : `rbac.role.${action}`;
}

export function RolesPage() {
  const { me, surface } = useSession();
  const roles = useRoles(surface);
  const [editing, setEditing] = useState<Role | "new" | null>(null);
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Roles"
        description="Roles bundle permissions. You can only grant permissions you hold yourself."
        actions={
          me.permissions.includes(perm(surface, "create")) ? (
            <Button onClick={() => setEditing("new")}>New role</Button>
          ) : null
        }
      />
      {editing ? (
        <RoleEditor
          key={editing === "new" ? "new" : editing.id}
          role={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      ) : null}
      {roles.isError ? <Alert variant="destructive">{roles.error.message}</Alert> : null}
      <div className="grid gap-3">
        {(roles.data ?? []).map((r) => (
          <Card key={r.id}>
            <CardContent className="flex flex-wrap items-center justify-between gap-3 pt-6">
              <div>
                <div className="font-medium">
                  {r.name} {r.is_system ? <Badge tone="info">system</Badge> : null}
                </div>
                <p className="text-sm text-muted-foreground">
                  {r.description || "—"} · {r.grants.length} permission{r.grants.length === 1 ? "" : "s"} ·{" "}
                  {r.holders} member{r.holders === 1 ? "" : "s"}
                </p>
              </div>
              {!r.is_system && me.permissions.includes(perm(surface, "edit")) ? (
                <Button size="sm" variant="outline" onClick={() => setEditing(r)}>
                  Edit
                </Button>
              ) : null}
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}

function groupByModule(perms: readonly PermissionItem[]) {
  const groups = new Map<string, PermissionItem[]>();
  for (const p of perms) groups.set(p.module_code, [...(groups.get(p.module_code) ?? []), p]);
  return [...groups.entries()];
}

function RoleEditor({ role, onClose }: { role: Role | null; onClose: () => void }) {
  const { me, surface } = useSession();
  const catalog = usePermissionCatalog(surface);
  const { createRole, updateRole, deleteRole } = useAccessMutations(surface);
  const [name, setName] = useState(role?.name ?? "");
  const [description, setDescription] = useState(role?.description ?? "");
  const [grants, setGrants] = useState<Record<string, Scope>>(
    Object.fromEntries((role?.grants ?? []).map((g) => [g.code, (g.data_scope ?? "all") as Scope])),
  );
  const held = useMemo(() => new Set(me.permissions), [me.permissions]);
  const err = createRole.error ?? updateRole.error ?? deleteRole.error;
  const fields = err instanceof ApiError ? err.fields : {};

  const save = async () => {
    const payload = {
      name,
      description,
      grants: Object.entries(grants).map(([code, data_scope]) => ({ code, data_scope })),
    };
    const op = role ? updateRole.mutateAsync({ id: role.id, data: payload }) : createRole.mutateAsync(payload);
    await op.then(onClose, () => undefined);
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{role ? `Edit ${role.name}` : "New role"}</CardTitle>
      </CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); void save(); }}>
          {err && !Object.keys(fields).length ? <Alert variant="destructive">{err.message}</Alert> : null}
          <div className="grid gap-4 md:grid-cols-2">
            <FormField label="Role name" name="role-name" value={name} onChange={(e) => setName(e.target.value)} error={fields.name?.join(" ")} />
            <FormField label="Description" name="role-description" value={description} onChange={(e) => setDescription(e.target.value)} />
          </div>
          <div className="grid gap-4">
            {groupByModule(catalog.data ?? []).map(([module, items]) => (
              <fieldset key={module} className="rounded-lg border border-border p-3">
                <legend className="px-1 text-sm font-medium capitalize">{module}</legend>
                <div className="grid gap-2">
                  {items.map((p) => {
                    const checked = p.code in grants;
                    const canGrant = held.has(p.code);
                    return (
                      <div key={p.code} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                        <label className={`flex items-center gap-2 ${canGrant || checked ? "" : "opacity-50"}`}>
                          <input
                            type="checkbox"
                            aria-label={p.code}
                            checked={checked}
                            disabled={!canGrant && !checked}
                            onChange={(e) => {
                              const next = { ...grants };
                              if (e.target.checked) next[p.code] = "all";
                              else delete next[p.code];
                              setGrants(next);
                            }}
                          />
                          <span>
                            {p.description || p.code} <code className="text-xs text-muted-foreground">{p.code}</code>
                          </span>
                        </label>
                        {checked ? (
                          <Select
                            aria-label={`Scope for ${p.code}`}
                            className="h-8 w-32"
                            value={grants[p.code]}
                            onChange={(e) => setGrants({ ...grants, [p.code]: e.target.value as Scope })}
                          >
                            {SCOPES.map((s) => (
                              <option key={s.value} value={s.value}>{s.label}</option>
                            ))}
                          </Select>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </fieldset>
            ))}
          </div>
          <div className="flex justify-between">
            <div className="flex gap-2">
              <Button type="submit" disabled={createRole.isPending || updateRole.isPending || !name.trim()}>Save role</Button>
              <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
            </div>
            {role && me.permissions.includes(perm(surface, "delete")) ? (
              <Button type="button" variant="destructive" disabled={deleteRole.isPending}
                onClick={() => deleteRole.mutateAsync(role.id).then(onClose, () => undefined)}>
                Delete role
              </Button>
            ) : null}
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
