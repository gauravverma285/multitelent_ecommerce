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

/** Login either signs in, or (console) asks for a second factor. */
export type LoginOutcome =
  | { kind: "signed_in" }
  | { kind: "mfa_required"; mfaToken: string }
  | { kind: "mfa_enrollment_required"; mfaToken: string };

export function useLogin(surface: Surface) {
  const api = clients[surface];
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (values: { email: string; password: string }): Promise<LoginOutcome> => {
      const data = (await api.login({ ...values, token_transport: "cookie" })).data as unknown as
        Record<string, unknown>;
      if (data.mfa_required) return { kind: "mfa_required", mfaToken: String(data.mfa_token) };
      if (data.mfa_enrollment_required) {
        return { kind: "mfa_enrollment_required", mfaToken: String(data.mfa_token) };
      }
      return { kind: "signed_in" };
    },
    onSuccess: async (outcome) => {
      if (outcome.kind === "signed_in") {
        await queryClient.invalidateQueries({ queryKey: api.meKey() });
      }
    },
  });
}

/** Completes a console sign-in that required MFA. */
export function useMfaSignIn() {
  const queryClient = useQueryClient();
  return {
    verify: useMutation({
      mutationFn: (v: { mfaToken: string; code: string }) =>
        platformApi.authMfaVerifyCreate({
          mfa_token: v.mfaToken,
          code: v.code,
          token_transport: "cookie",
        }),
      onSuccess: () => queryClient.invalidateQueries({ queryKey: platformApi.getAuthMeRetrieveQueryKey() }),
    }),
    startEnrollment: useMutation({
      mutationFn: async (mfaToken?: string) =>
        (await platformApi.authMfaEnrollStartCreate(mfaToken ? { mfa_token: mfaToken } : {})).data,
    }),
    confirmEnrollment: useMutation({
      mutationFn: async (v: { code: string; mfaToken?: string }) =>
        (
          await platformApi.authMfaEnrollConfirmCreate({
            code: v.code,
            ...(v.mfaToken ? { mfa_token: v.mfaToken } : {}),
            token_transport: "cookie",
          })
        ).data,
      // No session refresh here: the caller refreshes after the user has saved the recovery
      // codes; refreshing now would swap the UI and hide the codes.
    }),
    disable: useMutation({
      mutationFn: (v: { password: string; code: string }) => platformApi.authMfaDisableCreate(v),
    }),
  };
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
