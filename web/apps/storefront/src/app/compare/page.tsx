import type { Metadata } from "next";

import { StoreShell } from "@/components/store-shell";
import { CompareView } from "@/features/catalog/compare";
import { MAX_COMPARE } from "@/lib/compare";

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

export const metadata: Metadata = { title: "Compare products", robots: { index: false, follow: true } };

export default async function ComparePage({ searchParams }: Props) {
  const raw = (await searchParams).ids;
  const ids = [...new Set((typeof raw === "string" ? raw : "").split(",").map((x) => x.trim()).filter((x) => /^[0-9a-f-]{36}$/.test(x)))].slice(0, MAX_COMPARE);
  return (
    <StoreShell>
      <h1 className="mb-6 text-3xl font-bold tracking-tight">Compare products</h1>
      <CompareView ids={ids} />
    </StoreShell>
  );
}
