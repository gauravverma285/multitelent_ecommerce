import type { ReactNode } from "react";

import { StoreShell } from "@/components/store-shell";

/** Account and sign-in pages use the store shell; builder pages bring their own sections. */
export default function AccountLayout({ children }: { children: ReactNode }) {
  return <StoreShell>{children}</StoreShell>;
}
