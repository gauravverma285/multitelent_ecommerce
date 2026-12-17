import type * as adminApi from "@platform/api-client/admin";
import { describe, expect, it } from "vitest";

import { bookPayload, callbackUrl, emptyCourierForm, nothingToShip, problemActions, quotePayload, rateEta, shipmentActions } from "./courier-model";

const rate: adminApi.CourierRate = { code: "43", name: "Amazon Surface", charge: "54.00", cod_charge: "0.00", estimated_days: 4, etd: "" };

describe("courier booking payloads", () => {
  it("sends only the lines being shipped and the sizes given", () => {
    const form = { ...emptyCourierForm("acc", { a: 2, b: 0 }), weight_g: "900", height_cm: " ", length_cm: "1.5" };
    expect(quotePayload(form)).toEqual({ account: "acc", lines: { a: 2 }, weight_g: 900 });
  });

  it("books the chosen rate, or lets the account pick", () => {
    const form = emptyCourierForm("acc", { a: 1 });
    expect(bookPayload(form, rate)).toEqual({ account: "acc", lines: { a: 1 }, pickup: true, courier_code: "43", charge: "54.00" });
    expect(bookPayload({ ...form, pickup: false })).toEqual({ account: "acc", lines: { a: 1 }, pickup: false });
  });

  it("knows when nothing is selected", () => {
    expect(nothingToShip(emptyCourierForm("acc", { a: 0 }))).toBe(true);
    expect(nothingToShip(emptyCourierForm("acc", { a: 1 }))).toBe(false);
  });

  it("describes delivery estimates", () => {
    expect(rateEta(rate)).toBe("4 days");
    expect(rateEta({ ...rate, estimated_days: 1 })).toBe("1 day");
    expect(rateEta({ ...rate, estimated_days: null, etd: "Dec 20" })).toBe("Dec 20");
    expect(rateEta({ ...rate, estimated_days: null })).toBe("No estimate");
  });
});

describe("courier shipment actions", () => {
  const base = { is_courier: true, status: "pending_pickup", pickup_scheduled_for: null, rto_received_at: null };

  it("offers cancel and pickup only before collection", () => {
    expect(shipmentActions(base)).toMatchObject({ cancel: true, pickup: true, track: true, label: true });
    expect(shipmentActions({ ...base, pickup_scheduled_for: "2026-12-18T10:00:00Z" }).pickup).toBe(false);
    expect(shipmentActions({ ...base, status: "in_transit" })).toMatchObject({ cancel: false, pickup: false, track: true });
  });

  it("handles failed deliveries and returned parcels", () => {
    expect(shipmentActions({ ...base, status: "delivery_failed" }).ndr).toBe(true);
    expect(shipmentActions({ ...base, status: "rto_delivered" })).toMatchObject({ receivedBack: true, track: false });
    expect(shipmentActions({ ...base, status: "rto_delivered", rto_received_at: "2026-12-18T10:00:00Z" }).receivedBack).toBe(false);
    expect(problemActions("delivery_failed")).toEqual(["reattempt", "return"]);
    expect(problemActions("rto_in_transit")).toEqual([]);
    expect(problemActions("rto_delivered")).toEqual(["received_back"]);
  });

  it("offers nothing for shipments entered by hand", () => {
    expect(Object.values(shipmentActions({ ...base, is_courier: false })).some(Boolean)).toBe(false);
  });

  it("builds the update address on the store domain", () => {
    expect(callbackUrl("https://shop.example.com/", "/api/v1/store/courier-updates")).toBe("https://shop.example.com/api/v1/store/courier-updates");
  });
});
