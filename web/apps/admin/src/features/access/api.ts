"use client";

import * as adminApi from "@platform/api-client/admin";
import * as platformApi from "@platform/api-client/platform";
import { useMutation, useQuery } from "@tanstack/react-query";

import type { Surface } from "@/lib/host";
import { useInvalidatePrefix } from "@/lib/queries";

/**
 * Roles / staff / permissions share one contract under /api/v1/admin (store staff)
 * and /api/v1/platform (platform staff). The generated types are structurally
 * identical; the admin types are used for both.
 */
export type Staff = adminApi.Staff;
export type Role = adminApi.Role;
export type PermissionItem = adminApi.Permission;
export type Grant = adminApi.Grant;
export type OverrideItem = adminApi.Override;
export type Team = adminApi.Team;

const client = (surface: Surface) =>
  (surface === "console" ? platformApi : adminApi) as unknown as typeof adminApi;

export const prefixFor = (surface: Surface) =>
  surface === "console" ? "/api/v1/platform" : "/api/v1/admin";

export function usePermissionCatalog(surface: Surface) {
  return useQuery({
    queryKey: [`${prefixFor(surface)}/permissions`],
    queryFn: async ({ signal }) => (await client(surface).permissionsList({ signal })).data,
  });
}

export function useRoles(surface: Surface) {
  return useQuery({
    queryKey: [`${prefixFor(surface)}/roles`],
    queryFn: async ({ signal }) => (await client(surface).rolesList({ signal })).data,
  });
}

export function useStaffList(surface: Surface, q: string, page: number) {
  return useQuery({
    queryKey: [`${prefixFor(surface)}/staff`, { q, page }],
    queryFn: async ({ signal }) =>
      (await client(surface).staffList({ page, ...(q ? { q } : {}) }, { signal })).data,
  });
}

export function useStaffMember(surface: Surface, id: string) {
  return useQuery({
    queryKey: [`${prefixFor(surface)}/staff/${id}`],
    queryFn: async ({ signal }) => (await client(surface).staffRetrieve(id, { signal })).data,
  });
}

export function useTeams() {
  return useQuery({
    queryKey: ["/api/v1/admin/teams"],
    queryFn: async ({ signal }) => (await adminApi.teamsList({ signal })).data,
  });
}

/** All access mutations; each invalidates the surface's cached access data. */
export function useAccessMutations(surface: Surface) {
  const api = client(surface);
  const invalidate = useInvalidatePrefix();
  const refresh = () => {
    void invalidate(`${prefixFor(surface)}/staff`);
    void invalidate(`${prefixFor(surface)}/roles`);
    void invalidate(`${prefixFor(surface)}/teams`);
    void invalidate(`${prefixFor(surface)}/auth/me`);
  };
  // Called unconditionally and in a fixed order below, so it follows the rules of hooks.
  const useAccessMutation = <A, R>(fn: (a: A) => Promise<R>) =>
    useMutation({ mutationFn: fn, onSuccess: refresh });
  return {
    createRole: useAccessMutation((d: adminApi.RoleWriteRequest) => api.rolesCreate(d)),
    updateRole: useAccessMutation((v: { id: string; data: adminApi.PatchedRoleWriteRequest }) => api.rolesPartialUpdate(v.id, v.data)),
    deleteRole: useAccessMutation((id: string) => api.rolesDestroy(id)),
    invite: useAccessMutation((d: adminApi.StaffInviteRequest) => api.staffCreate(d)),
    updateStaff: useAccessMutation((v: { id: string; data: adminApi.PatchedStaffUpdateRequest }) => api.staffPartialUpdate(v.id, v.data)),
    setStatus: useAccessMutation((v: { id: string; status: "active" | "disabled" }) => api.staffStatusCreate(v.id, { status: v.status })),
    setRoles: useAccessMutation((v: { id: string; roleIds: string[] }) => api.staffRolesUpdate(v.id, { role_ids: v.roleIds })),
    setOverrides: useAccessMutation((v: { id: string; overrides: adminApi.OverrideRequest[] }) =>
      api.staffOverridesUpdate(v.id, { overrides: v.overrides }),
    ),
    resend: useAccessMutation((id: string) => api.staffResendInvitationCreate(id)),
    remove: useAccessMutation((id: string) => api.staffDestroy(id)),
    createTeam: useAccessMutation((d: adminApi.TeamWriteRequest) => adminApi.teamsCreate(d)),
    updateTeam: useAccessMutation((v: { id: string; data: adminApi.PatchedTeamWriteRequest }) => adminApi.teamsPartialUpdate(v.id, v.data)),
    deleteTeam: useAccessMutation((id: string) => adminApi.teamsDestroy(id)),
  };
}

export const SCOPES = [
  { value: "own", label: "Own" },
  { value: "assigned", label: "Assigned" },
  { value: "team", label: "Team" },
  { value: "all", label: "All" },
] as const;
