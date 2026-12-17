import { describe, expect, it } from "vitest";

import { deliveryBadge, resultText, toggleEvent } from "./model";

describe("webhooks model", () => {
  it("toggles events and keeps the server's order", () => {
    const all = ["order.created", "order.paid", "stock.low"];
    expect(toggleEvent(all, [], "stock.low")).toEqual(["stock.low"]);
    expect(toggleEvent(all, ["stock.low"], "order.created")).toEqual(["order.created", "stock.low"]);
    expect(toggleEvent(all, ["order.created", "stock.low"], "order.created")).toEqual(["stock.low"]);
  });

  it("describes deliveries", () => {
    expect(deliveryBadge({ status: "succeeded", attempts: 1 }).label).toBe("Delivered");
    expect(deliveryBadge({ status: "pending", attempts: 2 })).toEqual({ label: "Retrying (attempt 2 failed)", tone: "warning" });
    expect(deliveryBadge({ status: "gave_up", attempts: 8 }).tone).toBe("danger");
    expect(resultText({ response_status: 200, error: "" })).toBe("HTTP 200");
    expect(resultText({ response_status: 500, error: "The endpoint answered 500." })).toBe("HTTP 500: The endpoint answered 500.");
    expect(resultText({ response_status: null, error: "No answer from the endpoint: timed out" })).toBe("No answer from the endpoint: timed out");
  });
});
