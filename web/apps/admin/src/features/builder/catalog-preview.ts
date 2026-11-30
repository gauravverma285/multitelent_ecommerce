"use client";

import * as storeApi from "@platform/api-client/store";
import { type CatalogData, type PageContent, type ProductCardData, catalogQueries } from "@platform/sections";
import { useQueries, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

/**
 * Live catalog data for the editor preview: the same queries the storefront runs, against the
 * public store API of this store (so the preview shows exactly what shoppers will see).
 */
export function useCatalogPreview(content: PageContent): { catalog: CatalogData; currency: string } {
  const { products, needsCategories } = useMemo(() => catalogQueries(content), [content]);
  const lists = useQueries({
    queries: products.map((p) => ({
      queryKey: ["catalog-preview", p.query],
      queryFn: async ({ signal }: { signal: AbortSignal }) => {
        const params = Object.fromEntries(new URLSearchParams(p.query)) as storeApi.CatalogProductsListParams;
        return (await storeApi.catalogProductsList(params, { signal })).data.results as unknown as ProductCardData[];
      },
      staleTime: 30_000,
    })),
  });
  const cats = useQuery({
    queryKey: ["catalog-preview", "categories"],
    queryFn: async ({ signal }) => (await storeApi.catalogCategoriesList({ signal })).data,
    enabled: needsCategories,
    staleTime: 30_000,
  });
  const store = useQuery({
    queryKey: ["catalog-preview", "bootstrap"],
    queryFn: async ({ signal }) => (await storeApi.bootstrapRetrieve({ signal })).data,
    staleTime: 5 * 60_000,
  });
  const catalog: CatalogData = {
    products: Object.fromEntries(products.map((p, i) => [p.sectionId, lists[i]?.data ?? []])),
    categories: (cats.data ?? []).map((c) => ({ id: c.id, name: c.name, slug: c.slug, parent: c.parent ?? null, image_url: c.image_url ?? null })),
  };
  return { catalog, currency: store.data?.tenant.currency ?? "INR" };
}
