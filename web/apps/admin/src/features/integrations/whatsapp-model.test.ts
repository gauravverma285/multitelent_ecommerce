import type * as adminApi from "@platform/api-client/admin";
import { describe, expect, it } from "vitest";

import { applyTemplate, eventProblems, eventsForm, eventsPayload, messageTone, templateKey } from "./whatsapp-model";

const off = { enabled: false, template: "", language: "en", params: [] };
const saved: adminApi.WhatsAppEvents = {
  order_confirmed: { enabled: true, template: "order_confirmation", language: "en_US", params: ["customer_name", "order_number"] },
  shipped: off,
  out_for_delivery: off,
  delivered: off,
  delivery_failed: off,
  refund_issued: off,
};
const tpl = (name: string, language: string, params: number): adminApi.WhatsAppTemplate => ({ name, language, params, category: "UTILITY", body: "" });

describe("WhatsApp event mapping", () => {
  it("copies the saved events so edits do not touch them", () => {
    const form = eventsForm(saved);
    form.order_confirmed!.params.push("amount");
    expect(saved.order_confirmed.params).toEqual(["customer_name", "order_number"]);
  });

  it("sizes the values to the chosen template and keeps the ones already picked", () => {
    const form = eventsForm(saved);
    expect(applyTemplate(form.order_confirmed!, tpl("order_confirmation_v2", "en", 3))).toEqual({
      enabled: true,
      template: "order_confirmation_v2",
      language: "en",
      params: ["customer_name", "order_number", ""],
    });
    expect(applyTemplate(form.order_confirmed!, tpl("short", "hi", 1)).params).toEqual(["customer_name"]);
    expect(templateKey(tpl("a", "en", 0))).toBe("a|en");
  });

  it("finds what must be fixed before saving", () => {
    const form = eventsForm(saved);
    expect(eventProblems(form)).toEqual({});
    form.shipped = { ...off, enabled: true };
    form.delivered = { enabled: true, template: "done", language: "en", params: ["order_number", ""] };
    expect(eventProblems(form)).toEqual({ shipped: "Choose a template.", delivered: "Choose a value for each placeholder." });
    expect(eventProblems({ order_confirmed: form.order_confirmed! }, [tpl("order_confirmation", "en_US", 3)])).toEqual({
      order_confirmed: "This template needs 3 values.",
    });
    expect(eventProblems({ order_confirmed: form.order_confirmed! }, [tpl("order_confirmation", "en_US", 2)])).toEqual({});
  });

  it("sends every event with blank values dropped", () => {
    const form = eventsForm(saved);
    form.refund_issued = { enabled: false, template: " refund ", language: "", params: ["amount", ""] };
    const body = eventsPayload(form);
    expect(body.refund_issued).toEqual({ enabled: false, template: "refund", language: "en", params: ["amount"] });
    expect(Object.keys(body)).toHaveLength(6);
  });

  it("colours message statuses", () => {
    expect(messageTone("read")).toBe("success");
    expect(messageTone("failed")).toBe("danger");
    expect(messageTone("queued")).toBe("warning");
    expect(messageTone("accepted")).toBe("info");
  });
});
