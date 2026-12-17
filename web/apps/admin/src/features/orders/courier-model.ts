import type * as adminApi from "@platform/api-client/admin";

/** What staff fill in to book a courier for (part of) an order. */
export type CourierForm = {
  account: string;
  /** order line id -> quantity to put in this parcel */
  lines: Record<string, number>;
  weight_g: string;
  length_cm: string;
  width_cm: string;
  height_cm: string;
  pickup: boolean;
};

export const emptyCourierForm = (account: string, lines: Record<string, number>): CourierForm => ({
  account,
  lines,
  weight_g: "",
  length_cm: "",
  width_cm: "",
  height_cm: "",
  pickup: true,
});

const whole = (v: string): number | undefined => {
  const n = Number(v.trim());
  return v.trim() && Number.isInteger(n) && n > 0 ? n : undefined;
};

/** The parcel and lines part of a rates or booking request: empty sizes use the account's default box. */
export function quotePayload(form: CourierForm): adminApi.CourierQuoteRequestRequest {
  const body: adminApi.CourierQuoteRequestRequest = {
    account: form.account,
    lines: Object.fromEntries(Object.entries(form.lines).filter(([, q]) => q > 0)),
  };
  const dims = { weight_g: whole(form.weight_g), length_cm: whole(form.length_cm), width_cm: whole(form.width_cm), height_cm: whole(form.height_cm) };
  for (const [k, v] of Object.entries(dims)) if (v !== undefined) (body as unknown as Record<string, unknown>)[k] = v;
  return body;
}

/** A booking with the chosen rate (or the account's default courier when none was chosen). */
export function bookPayload(form: CourierForm, rate?: adminApi.CourierRate): adminApi.CourierBookRequest {
  return {
    ...quotePayload(form),
    pickup: form.pickup,
    ...(rate ? { courier_code: rate.code, charge: rate.charge } : {}),
  };
}

export const nothingToShip = (form: CourierForm) => Object.values(form.lines).every((q) => !q);

/** Days, if the courier gave an estimate. */
export function rateEta(rate: adminApi.CourierRate): string {
  if (rate.estimated_days) return `${rate.estimated_days} day${rate.estimated_days === 1 ? "" : "s"}`;
  return rate.etd || "No estimate";
}

export type ProblemAction = "reattempt" | "return" | "received_back";

/** What staff can do about a delivery problem, by the shipment's status. */
export function problemActions(status: string): ProblemAction[] {
  if (status === "delivery_failed") return ["reattempt", "return"];
  if (status === "rto_delivered") return ["received_back"];
  return []; // on its way back: wait for it
}

/** Courier shipment actions offered on the order page. */
export function shipmentActions(s: Pick<adminApi.AdminShipment, "is_courier" | "status" | "pickup_scheduled_for" | "rto_received_at">) {
  if (!s.is_courier) return { label: false, cancel: false, pickup: false, track: false, ndr: false, receivedBack: false };
  const open = !["delivered", "cancelled", "rto_delivered"].includes(s.status);
  return {
    label: s.status !== "cancelled",
    cancel: s.status === "pending_pickup",
    pickup: s.status === "pending_pickup" && !s.pickup_scheduled_for,
    track: open,
    ndr: s.status === "delivery_failed",
    receivedBack: s.status === "rto_delivered" && !s.rto_received_at,
  };
}

/** The address couriers send updates to, on this store's own domain. */
export function callbackUrl(storeOrigin: string, path: string): string {
  return `${storeOrigin.replace(/\/+$/, "")}${path}`;
}
