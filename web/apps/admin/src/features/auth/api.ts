"use client";

import * as adminApi from "@platform/api-client/admin";
import * as platformApi from "@platform/api-client/platform";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { Surface } from "@/lib/host";

/**
 * The console (platform realm) and tenant admin (tenant_staff realm) expose
 * the same auth contract under different API namespaces. These hooks wrap the
 * generated clients so screens can be shared between both surfaces.
 */
const clients = {
  console: {
    me: platformApi.authMeRetrieve,
    meKey: platformApi.getAuthMeRetrieveQueryKey,
    login: platformApi.authLoginCreate,
    logout: platformApi.authLogoutCreate,
    logoutAll: platformApi.authLogoutAllCreate,
    changePassword: platformApi.authPasswordChangeCreate,
  },
  tenant: {
    me: adminApi.authMeRetrieve,
    meKey: adminApi.getAuthMeRetrieveQueryKey,
    login: adminApi.authLoginCreate,
    logout: adminApi.authLogoutCreate,
    logoutAll: adminApi.authLogoutAllCreate,
    changePassword: adminApi.authPasswordChangeCreate,
  },
} as const;

export type Me = adminApi.Me;

export function useMe(surface: Surface) {
  const api = clients[surface];
  return useQuery({
    queryKey: api.meKey(),
    queryFn: async ({ signal }) => (await api.me({ signal })).data,
  });
}

export function useLogin(surface: Surface) {
  const api = clients[surface];
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (values: { email: string; password: string }) =>
      (await api.login({ ...values, token_transport: "cookie" })).data,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: api.meKey() });
    },
  });
}

export function useLogout(surface: Surface, { everywhere = false } = {}) {
  const api = clients[surface];
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      if (everywhere) await api.logoutAll();
      else await api.logout({});
    },
    onSettled: () => queryClient.clear(),
  });
}

export function useChangePassword(surface: Surface) {
  const api = clients[surface];
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (values: { current_password: string; new_password: string }) =>
      api.changePassword(values),
    // The backend revokes every session after a password change.
    onSuccess: () => queryClient.clear(),
  });
}
