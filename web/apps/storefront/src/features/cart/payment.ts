"use client";

/**
 * Online payment in the browser. Razorpay Checkout (hosted by Razorpay) collects the card / UPI
 * details, so they never reach our servers; we only receive Razorpay's ids and signature, which
 * the backend verifies before the order is marked paid. In development the backend's simulator
 * stands in for Razorpay and the same server-side verification runs.
 */
import * as store from "@platform/api-client/store";

type Handler = (res: { razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string }) => void;

interface RazorpayOptions {
  key: string;
  order_id: string;
  amount: number;
  currency: string;
  name: string;
  description: string;
  prefill?: { name?: string; email?: string; contact?: string };
  handler: Handler;
  modal?: { ondismiss?: () => void };
  theme?: { color?: string };
}

declare global {
  interface Window {
    Razorpay?: new (options: RazorpayOptions) => { open: () => void };
  }
}

const SCRIPT = "https://checkout.razorpay.com/v1/checkout.js";

function loadScript(): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const el = document.createElement("script");
    el.src = SCRIPT;
    el.async = true;
    el.onload = () => resolve();
    el.onerror = () => reject(new Error("Razorpay Checkout could not be loaded. Check your connection."));
    document.head.appendChild(el);
  });
}

/** Simulated payment (development / CI): ask the backend for what Razorpay would return. */
export async function paySimulated(orderNumber: string): Promise<store.OrderDetail> {
  const sim = (await store.accountOrdersSimulatePaymentCreate(orderNumber)).data;
  return (await store.accountOrdersVerifyPaymentCreate(orderNumber, sim)).data;
}

/** Open Razorpay Checkout; resolves with the verified order, rejects if the shopper closes it. */
export async function payWithRazorpay(
  orderNumber: string,
  params: store.PaymentParams,
  info: { storeName: string; email?: string; name?: string; phone?: string },
): Promise<store.OrderDetail> {
  await loadScript();
  return new Promise((resolve, reject) => {
    const checkout = new window.Razorpay!({
      key: params.key_id,
      order_id: params.order_id,
      amount: params.amount,
      currency: params.currency,
      name: info.storeName,
      description: `Order ${orderNumber}`,
      prefill: { name: info.name, email: info.email, contact: info.phone },
      handler: (res) => {
        store.accountOrdersVerifyPaymentCreate(orderNumber, res).then((r) => resolve(r.data), reject);
      },
      modal: { ondismiss: () => reject(new Error("Payment was not completed.")) },
    });
    checkout.open();
  });
}
