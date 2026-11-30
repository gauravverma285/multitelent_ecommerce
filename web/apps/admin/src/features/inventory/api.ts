"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

const P = "/api/v1/admin/inventory";
const k = (...parts: unknown[]) => [P, ...parts];

export type Location = adminApi.Location;
export type VariantRef = adminApi.VariantRef;

export const useLocations = () =>
  useQuery({ queryKey: k("locations"), queryFn: async ({ signal }) => (await adminApi.inventoryLocationsList({ signal })).data });

export const useStockSettings = () =>
  useQuery({ queryKey: k("settings"), queryFn: async ({ signal }) => (await adminApi.inventorySettingsRetrieve({ signal })).data });

export const useStock = (params: adminApi.InventoryStockListParams) =>
  useQuery({
    queryKey: k("stock", params),
    queryFn: async ({ signal }) => (await adminApi.inventoryStockList(params, { signal })).data,
    placeholderData: (prev) => prev,
  });

export const useStockDetail = (variantId: string) =>
  useQuery({ queryKey: k("stock", variantId), queryFn: async ({ signal }) => (await adminApi.inventoryStockRetrieve(variantId, { signal })).data });

export const useTransfers = () =>
  useQuery({ queryKey: k("transfers"), queryFn: async ({ signal }) => (await adminApi.inventoryTransfersList({}, { signal })).data });

export const useSuppliers = () =>
  useQuery({ queryKey: k("suppliers"), queryFn: async ({ signal }) => (await adminApi.inventorySuppliersList({ signal })).data });

export const usePurchaseOrders = (status?: string) =>
  useQuery({
    queryKey: k("purchase-orders", status ?? ""),
    queryFn: async ({ signal }) => (await adminApi.inventoryPurchaseOrdersList(status ? { status } : {}, { signal })).data,
  });

export const usePurchaseOrder = (id: string) =>
  useQuery({ queryKey: k("purchase-orders", "one", id), queryFn: async ({ signal }) => (await adminApi.inventoryPurchaseOrdersRetrieve(id, { signal })).data });

export const useCounts = () =>
  useQuery({ queryKey: k("counts"), queryFn: async ({ signal }) => (await adminApi.inventoryCountsList({}, { signal })).data });

export const useMovements = (params: adminApi.InventoryMovementsListParams) =>
  useQuery({
    queryKey: k("movements", params),
    queryFn: async ({ signal }) => (await adminApi.inventoryMovementsList(params, { signal })).data,
    placeholderData: (prev) => prev,
  });

export const useLowStock = () =>
  useQuery({ queryKey: k("low-stock"), queryFn: async ({ signal }) => (await adminApi.inventoryReportsLowStockList({ signal })).data });

export const useValuation = () =>
  useQuery({ queryKey: k("valuation"), queryFn: async ({ signal }) => (await adminApi.inventoryReportsValuationRetrieve({ signal })).data });

/** Every inventory mutation refreshes all inventory queries (stock moves touch many views). */
export function useInventoryMutation<TVars, TData>(fn: (v: TVars) => Promise<TData>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    // Refresh in the background: callers close their forms right away instead of waiting for
    // every inventory query to refetch (which let a quick second click be undone).
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: [P] });
    },
  });
}

export async function lookupVariant(code: string): Promise<VariantRef> {
  return (await adminApi.inventoryStockLookupRetrieve({ code })).data;
}

export function errorText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? `${f[0]}: ${f[1].join(" ")}` : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

export { adminApi };
