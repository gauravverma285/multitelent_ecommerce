import type { ReactNode } from "react";

import { SiteHeader } from "@/components/site-header";

/** Account and sign-in pages use a simple header; builder pages bring their own. */
export default function AccountLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <SiteHeader />
      <main className="mx-auto w-full max-w-6xl px-4 py-8">{children}</main>
    </>
  );
}
