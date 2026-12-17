import type * as adminApi from "@platform/api-client/admin";
import { describe, expect, it } from "vitest";

import { deliveryText, errorMap, initialForm, ratesPayload, secretHint, statusBadge, toPayload } from "./model";

const field = (over: Partial<adminApi.IntegrationField>): adminApi.IntegrationField => ({
  name: "x",
  label: "X",
  secret: false,
  required: true,
  help: "",
  kind: "text",
  choices: [],
  max_length: 500,
  ...over,
});

const provider: adminApi.IntegrationProvider = {
  code: "shiprocket",
  name: "Shiprocket",
  kind: "courier",
  description: "",
  docs_url: "https://example.test",
  modes: ["test", "live"],
  sellers: true,
  credentials: [field({ name: "email", label: "API user email" }), field({ name: "password", label: "Password", secret: true })],
  settings: [
    field({ name: "pickup", label: "Pickup", required: false }),
    field({ name: "cod", label: "Allow COD", kind: "boolean", required: false }),
    field({ name: "weight", label: "Default weight", kind: "number", required: false }),
  ],
  setup_notes: [],
};

const account: adminApi.IntegrationAccount = {
  id: "a1",
  provider: "shiprocket",
  provider_name: "Shiprocket",
  kind: "courier",
  seller: null,
  seller_name: "",
  mode: "test",
  label: "Main",
  status: "active",
  credentials: [
    { name: "email", label: "API user email", secret: false, set: true, value: "api@store.test", hint: "" },
    { name: "password", label: "Password", secret: true, set: true, value: "", hint: "…1234" },
  ],
  credentials_unreadable: false,
  settings: { pickup: "Warehouse", cod: true, weight: 500 },
  last_checked_at: null,
  last_check_ok: true,
  last_check_message: "",
  callback_token: "t",
  created_at: "",
  updated_at: "",
};

describe("integration account form", () => {
  it("starts a new account with the provider's name, the last mode and empty fields", () => {
    const f = initialForm(provider);
    expect(f).toEqual({
      label: "Shiprocket",
      mode: "live",
      credentials: { email: "", password: "" },
      settings: { pickup: "", cod: "false", weight: "" },
    });
  });

  it("sends every field for a new account, converting numbers and yes/no", () => {
    const f = initialForm(provider);
    f.credentials = { email: "api@store.test", password: "s3cret" };
    f.settings = { pickup: "Warehouse", cod: "true", weight: "750" };
    expect(toPayload(provider, f)).toEqual({
      provider: "shiprocket",
      label: "Shiprocket",
      mode: "live",
      credentials: { email: "api@store.test", password: "s3cret" },
      settings: { pickup: "Warehouse", cod: true, weight: 750 },
    });
  });

  it("never prefills a saved secret and sends only changes for an existing account", () => {
    const f = initialForm(provider, account);
    expect(f.credentials).toEqual({ email: "api@store.test", password: "" });
    expect(f.settings).toEqual({ pickup: "Warehouse", cod: "true", weight: "500" });
    expect(toPayload(provider, f, account)).toEqual({});

    f.settings.weight = "600";
    f.label = "Shiprocket main";
    expect(toPayload(provider, f, account)).toEqual({ label: "Shiprocket main", settings: { weight: 600 } });

    f.credentials.password = "new-pass";
    expect(toPayload(provider, f, account).credentials).toEqual({ password: "new-pass" });
  });

  it("explains saved secrets and maps server errors", () => {
    expect(secretHint(account, "password", "From the API user page")).toBe("Saved (…1234). Leave empty to keep it.");
    expect(secretHint(undefined, "password", "From the API user page")).toBe("From the API user page");
    expect(errorMap({ "credentials.email": ["This field is required."] })).toEqual({ "credentials.email": "This field is required." });
    expect(statusBadge("error")).toEqual({ label: "Needs attention", tone: "danger" });
  });
});

describe("courier rates", () => {
  it("builds the rate check body and delivery text", () => {
    expect(ratesPayload({ delivery_postcode: " 560001 ", weight_g: "", cod: true, value: "999" })).toEqual({
      delivery_postcode: "560001",
      weight_g: null,
      cod: true,
      value: "999",
    });
    expect(ratesPayload({ delivery_postcode: "560001", weight_g: "750", cod: false, value: "" }).weight_g).toBe(750);
    expect(deliveryText({ estimated_days: 4, etd: "Jul 01, 2024" })).toBe("4 days (by Jul 01, 2024)");
    expect(deliveryText({ estimated_days: 1, etd: "" })).toBe("1 day");
    expect(deliveryText({ estimated_days: null, etd: "" })).toBe("—");
  });
});
