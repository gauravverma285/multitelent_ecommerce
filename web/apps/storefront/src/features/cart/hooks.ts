"use client";

import * as store from "@platform/api-client/store";
import { ApiError } from "@platform/api-client/http";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

export const CART_KEY = ["/api/v1/store/cart"];
export const ORDERS_KEY = ["/api/v1/store/account/orders"];

export type Cart = store.Cart;
export type OrderDetail = store.OrderDetail;
export type PaymentParams = store.PaymentParams;

export function useCart() {
  return useQuery({
    queryKey: CART_KEY,
    queryFn: async ({ signal }) => (await store.cartRetrieve({ signal })).data,
    staleTime: 10_000,
  });
}

export function useCartMutations() {
  const qc = useQueryClient();
  const set = (cart: store.Cart) => qc.setQueryData(CART_KEY, cart);
  return {
    add: useMutation({
      mutationFn: async (v: store.AddToCartRequest) => (await store.cartLinesCreate(v)).data,
      onSuccess: set,
    }),
    setQuantity: useMutation({
      mutationFn: async (v: { id: string; quantity: number }) => (await store.cartLinesPartialUpdate(v.id, { quantity: v.quantity })).data,
      onSuccess: set,
    }),
    remove: useMutation({
      mutationFn: async (id: string) => (await store.cartLinesDestroy(id)).data,
      onSuccess: set,
    }),
    applyCoupon: useMutation({
      mutationFn: async (code: string) => (await store.cartCouponCreate({ code })).data,
      onSuccess: set,
    }),
    removeCoupon: useMutation({
      mutationFn: async () => (await store.cartCouponDestroy()).data,
      onSuccess: set,
    }),
    setPoints: useMutation({
      mutationFn: async (use: boolean) => (await store.cartPointsUpdate({ use })).data,
      onSuccess: set,
    }),
    addGiftCard: useMutation({
      mutationFn: async (code: string) => (await store.cartGiftCardsCreate({ code })).data,
      onSuccess: set,
    }),
    removeGiftCard: useMutation({
      mutationFn: async (id: string) => (await store.cartGiftCardsDestroy(id)).data,
      onSuccess: set,
    }),
  };
}

export function useCheckoutOptions() {
  return useQuery({
    queryKey: ["/api/v1/store/checkout/options"],
    queryFn: async ({ signal }) => (await store.checkoutOptionsRetrieve({ signal })).data,
  });
}

/** A signed-in customer's order, or a guest's when ``guestKey`` (from the order link) is given. */
export function useOrder(number: string, guestKey?: string) {
  return useQuery({
    queryKey: guestKey !== undefined ? ["guest-order", number, guestKey] : [...ORDERS_KEY, number],
    queryFn: async ({ signal }) =>
      guestKey !== undefined
        ? (await store.guestOrdersRetrieve(number, { key: guestKey }, { signal })).data
        : (await store.accountOrdersRetrieve(number, { signal })).data,
    retry: guestKey !== undefined ? false : undefined,
  });
}

export function useOrders() {
  return useQuery({
    queryKey: ORDERS_KEY,
    queryFn: async ({ signal }) => (await store.accountOrdersList({}, { signal })).data,
  });
}

export function apiErrorText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    const f = Object.entries(err.fields)[0];
    return f ? f[1].join(" ") : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

export function formatMoney(amount: string | number | null | undefined, currency = "INR"): string {
  if (amount === null || amount === undefined || amount === "") return "";
  const n = Number(amount);
  try {
    return new Intl.NumberFormat("en-IN", { style: "currency", currency }).format(n);
  } catch {
    return `${n.toFixed(2)} ${currency}`;
  }
}

export const STATUS_LABEL: Record<string, string> = {
  pending_payment: "Awaiting payment",
  confirmed: "Confirmed",
  processing: "Processing",
  packed: "Packed",
  partially_fulfilled: "Partially shipped",
  shipped: "Shipped",
  out_for_delivery: "Out for delivery",
  delivered: "Delivered",
  cancelled: "Cancelled",
  returned: "Returned",
  refunded: "Refunded",
};
