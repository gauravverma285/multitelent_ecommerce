"use client";

import type { StoreBootstrap } from "@platform/api-client/store";
import { createContext, useContext, type ReactNode } from "react";

const StoreContext = createContext<StoreBootstrap | null>(null);

export function StoreProvider({ value, children }: { value: StoreBootstrap; children: ReactNode }) {
  return <StoreContext.Provider value={value}>{children}</StoreContext.Provider>;
}

export function useStore(): StoreBootstrap {
  const ctx = useContext(StoreContext);
  if (!ctx) throw new Error("useStore must be used inside <StoreProvider>.");
  return ctx;
}
