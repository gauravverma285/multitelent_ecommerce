"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

const P = "/api/v1/admin/catalog";
export const KEYS = {
  categories: [`${P}/categories`],
  attributes: [`${P}/attributes`],
  products: [`${P}/products`],
  product: (id: string) => [`${P}/products`, id],
  applicable: (ids: string[]) => [`${P}/attributes/applicable`, ids.join(",")],
};

export type Category = adminApi.Category;
export type Attribute = adminApi.Attribute;
export type ProductList = adminApi.ProductList;

export function useCategories() {
  return useQuery({
    queryKey: KEYS.categories,
    queryFn: async ({ signal }) => (await adminApi.catalogCategoriesList({ signal })).data,
  });
}

export function useAttributes() {
  return useQuery({
    queryKey: KEYS.attributes,
    queryFn: async ({ signal }) => (await adminApi.catalogAttributesList({ signal })).data,
  });
}

/** Attributes that apply to a product in these categories (inherited from ancestors). */
export function useApplicableAttributes(categoryIds: string[]) {
  const ids = [...new Set(categoryIds.filter(Boolean))].sort();
  return useQuery({
    queryKey: KEYS.applicable(ids),
    queryFn: async ({ signal }) =>
      (await adminApi.catalogAttributesApplicableList({ categories: ids.join(",") }, { signal })).data,
    placeholderData: (prev) => prev,
  });
}

export function useProducts(params: adminApi.CatalogProductsListParams) {
  return useQuery({
    queryKey: [...KEYS.products, params],
    queryFn: async ({ signal }) => (await adminApi.catalogProductsList(params, { signal })).data,
    placeholderData: (prev) => prev,
  });
}

export function useProduct(id: string | null) {
  return useQuery({
    queryKey: KEYS.product(id ?? "new"),
    queryFn: async ({ signal }) => (await adminApi.catalogProductsRetrieve(id!, { signal })).data,
    enabled: Boolean(id),
    refetchOnWindowFocus: false,
  });
}

export function useProductFiles(id: string | null, enabled: boolean) {
  return useQuery({
    queryKey: [...KEYS.product(id ?? "new"), "files"],
    queryFn: async ({ signal }) => (await adminApi.catalogProductsFilesList(id!, { signal })).data,
    enabled: Boolean(id) && enabled,
  });
}

export function useCatalogMutations() {
  const qc = useQueryClient();
  const refreshCategories = () => qc.invalidateQueries({ queryKey: KEYS.categories });
  const refreshAttributes = () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: KEYS.attributes }),
      qc.invalidateQueries({ queryKey: [`${P}/attributes/applicable`] }),
    ]);
  const refreshProducts = () => qc.invalidateQueries({ queryKey: KEYS.products });
  return {
    createCategory: useMutation({
      mutationFn: async (v: adminApi.CategoryWriteRequest) => (await adminApi.catalogCategoriesCreate(v)).data,
      onSuccess: refreshCategories,
    }),
    updateCategory: useMutation({
      mutationFn: async (v: { id: string; data: adminApi.PatchedCategoryWriteRequest }) =>
        (await adminApi.catalogCategoriesPartialUpdate(v.id, v.data)).data,
      onSuccess: refreshCategories,
    }),
    moveCategory: useMutation({
      mutationFn: async (v: { id: string; direction: "up" | "down" }) =>
        (await adminApi.catalogCategoriesMoveCreate(v.id, { direction: v.direction })).data,
      onSuccess: refreshCategories,
    }),
    setCategoryAttributes: useMutation({
      mutationFn: async (v: { id: string; attributes: string[] }) =>
        (await adminApi.catalogCategoriesAttributesUpdate(v.id, { attributes: v.attributes })).data,
      onSuccess: () => Promise.all([refreshCategories(), refreshAttributes()]),
    }),
    deleteCategory: useMutation({
      mutationFn: async (id: string) => {
        await adminApi.catalogCategoriesDestroy(id);
      },
      onSuccess: refreshCategories,
    }),
    saveAttribute: useMutation({
      mutationFn: async (v: { id: string | null; data: adminApi.AttributeWriteRequest }) =>
        v.id
          ? (await adminApi.catalogAttributesPartialUpdate(v.id, v.data)).data
          : (await adminApi.catalogAttributesCreate(v.data)).data,
      onSuccess: refreshAttributes,
    }),
    deleteAttribute: useMutation({
      mutationFn: async (id: string) => {
        await adminApi.catalogAttributesDestroy(id);
      },
      onSuccess: refreshAttributes,
    }),
    saveProduct: useMutation({
      mutationFn: async (v: { id: string | null; data: adminApi.ProductWriteRequest }) =>
        v.id
          ? (await adminApi.catalogProductsUpdate(v.id, v.data)).data
          : (await adminApi.catalogProductsCreate(v.data)).data,
      onSuccess: (p) => {
        qc.setQueryData(KEYS.product(p.id), p);
        void refreshProducts();
      },
    }),
    duplicate: useMutation({
      mutationFn: async (id: string) => (await adminApi.catalogProductsDuplicateCreate(id)).data,
      onSuccess: refreshProducts,
    }),
    bulk: useMutation({
      mutationFn: async (v: adminApi.BulkRequest) => (await adminApi.catalogProductsBulkCreate(v)).data,
      onSuccess: refreshProducts,
    }),
    matrix: useMutation({
      mutationFn: async (v: adminApi.MatrixRequest) => (await adminApi.catalogProductsVariantMatrixCreate(v)).data,
    }),
    uploadFile: useMutation({
      mutationFn: async (v: { id: string; file: File }) => (await adminApi.catalogProductsFilesCreate(v.id, { file: v.file })).data,
      onSuccess: (_d, v) => qc.invalidateQueries({ queryKey: KEYS.product(v.id) }),
    }),
    deleteFile: useMutation({
      mutationFn: async (v: { id: string; fileId: string }) => {
        await adminApi.catalogProductsFilesDestroy(v.id, v.fileId);
      },
      onSuccess: (_d, v) => qc.invalidateQueries({ queryKey: KEYS.product(v.id) }),
    }),
    uploadDocument: useMutation({
      mutationFn: async (file: File) => (await adminApi.catalogDocumentsCreate({ file })).data,
    }),
  };
}

/** First human-readable message from an API error (field errors first). */
export function errorText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? `${f[0]}: ${f[1].join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}
