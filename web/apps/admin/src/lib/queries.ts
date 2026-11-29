"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

/** Invalidate every cached query whose URL starts with `prefix` (generated keys start with the URL). */
export function useInvalidatePrefix() {
  const queryClient = useQueryClient();
  return useCallback(
    (prefix: string) =>
      queryClient.invalidateQueries({
        predicate: (q) => typeof q.queryKey[0] === "string" && q.queryKey[0].startsWith(prefix),
      }),
    [queryClient],
  );
}
