"use client";

import { ApiError } from "@platform/api-client/http";
import {
  Alert,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  FormField,
  PageHeader,
} from "@platform/ui";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";

import { type Team, useAccessMutations, useStaffList, useTeams } from "./api";

export function TeamsPage() {
  const { me } = useSession();
  const teams = useTeams();
  const [editing, setEditing] = useState<Team | "new" | null>(null);
  const canEdit = me.permissions.includes("staff.team.edit");
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Teams"
        description="Teams decide what “team” scope means: people see records of their teammates."
        actions={canEdit ? <Button onClick={() => setEditing("new")}>New team</Button> : null}
      />
      {editing ? <TeamEditor key={editing === "new" ? "new" : editing.id} team={editing === "new" ? null : editing} onClose={() => setEditing(null)} /> : null}
      {teams.isError ? <Alert variant="destructive">{teams.error.message}</Alert> : null}
      {teams.data && teams.data.length === 0 ? <EmptyState>No teams yet.</EmptyState> : null}
      {(teams.data ?? []).map((t) => (
        <Card key={t.id}>
          <CardContent className="flex items-center justify-between pt-6">
            <div>
              <div className="font-medium">{t.name}</div>
              <p className="text-sm text-muted-foreground">{t.member_ids.length} member{t.member_ids.length === 1 ? "" : "s"}</p>
            </div>
            {canEdit ? <Button size="sm" variant="outline" onClick={() => setEditing(t)}>Edit</Button> : null}
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

function TeamEditor({ team, onClose }: { team: Team | null; onClose: () => void }) {
  const staff = useStaffList("tenant", "", 1);
  const { createTeam, updateTeam, deleteTeam } = useAccessMutations("tenant");
  const [name, setName] = useState(team?.name ?? "");
  const [members, setMembers] = useState<string[]>([...(team?.member_ids ?? [])]);
  const err = createTeam.error ?? updateTeam.error ?? deleteTeam.error;
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">{team ? `Edit ${team.name}` : "New team"}</CardTitle></CardHeader>
      <CardContent>
        <form
          className="grid gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            const data = { name, member_ids: members };
            const op = team ? updateTeam.mutateAsync({ id: team.id, data }) : createTeam.mutateAsync(data);
            await op.then(onClose, () => undefined);
          }}
        >
          {err ? <Alert variant="destructive">{err instanceof ApiError ? err.message : "Something went wrong."}</Alert> : null}
          <FormField label="Team name" name="team-name" value={name} onChange={(e) => setName(e.target.value)} />
          <fieldset className="grid gap-2 text-sm">
            <legend className="mb-1 font-medium">Members</legend>
            {(staff.data?.results ?? []).map((s) => (
              <label key={s.id} className="flex items-center gap-2">
                <input type="checkbox" checked={members.includes(s.id)}
                  onChange={(e) => setMembers(e.target.checked ? [...members, s.id] : members.filter((m) => m !== s.id))} />
                {s.email}
              </label>
            ))}
          </fieldset>
          <div className="flex justify-between">
            <div className="flex gap-2">
              <Button type="submit" disabled={!name.trim()}>Save team</Button>
              <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
            </div>
            {team ? (
              <Button type="button" variant="destructive" onClick={() => deleteTeam.mutateAsync(team.id).then(onClose, () => undefined)}>Delete team</Button>
            ) : null}
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
