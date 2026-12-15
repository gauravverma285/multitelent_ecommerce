"use client";

import { ApiError } from "@platform/api-client/http";
import { safeLocalPath } from "@platform/ui";
import { getAuthMeRetrieveQueryKey, useAuthMeRetrieve } from "@platform/api-client/store";
import { useQueryClient } from "@tanstack/react-query";

/** Current customer, or null when signed out. Never retries a 401. */
export function useCustomer() {
  const query = useAuthMeRetrieve({ query: { retry: false } });
  const signedOut = query.error instanceof ApiError && query.error.status === 401;
  return {
    customer: query.data?.data.user ?? null,
    isLoading: query.isPending && !signedOut,
    signedOut,
  };
}

export function useRefreshCustomer() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: getAuthMeRetrieveQueryKey() });
}

/** Map backend field errors onto react-hook-form. */
export function applyFieldErrors(
  error: unknown,
  setError: (name: never, value: { message: string }) => void,
): boolean {
  if (!(error instanceof ApiError) || !Object.keys(error.fields).length) return false;
  for (const [field, messages] of Object.entries(error.fields)) {
    setError(field as never, { message: messages.join(" ") });
  }
  return true;
}

export function safeNext(raw: string | null): string {
  return safeLocalPath(raw, "/account");
}
