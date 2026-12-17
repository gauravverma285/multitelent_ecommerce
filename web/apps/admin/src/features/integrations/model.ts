import type * as adminApi from "@platform/api-client/admin";

/** Form values: every field is edited as text (booleans as "true" / "false"). */
export type Values = Record<string, string>;

export interface FormState {
  label: string;
  mode: string;
  credentials: Values;
  settings: Values;
}

const STATUS: Record<adminApi.IntegrationAccountStatusEnum, { label: string; tone: "neutral" | "success" | "warning" | "danger" }> = {
  draft: { label: "Not enabled", tone: "neutral" },
  active: { label: "Active", tone: "success" },
  error: { label: "Needs attention", tone: "danger" },
  disabled: { label: "Disabled", tone: "warning" },
};

export function statusBadge(status: adminApi.IntegrationAccountStatusEnum) {
  return STATUS[status];
}

export const KIND_LABEL: Record<adminApi.IntegrationProviderKindEnum, string> = {
  courier: "Courier",
  messaging: "Messaging",
  payouts: "Payouts",
};

function asText(value: unknown): string {
  if (value === undefined || value === null) return "";
  return typeof value === "boolean" ? String(value) : String(value);
}

/** Initial form values: from the saved account, or empty for a new one. Secrets always start empty. */
export function initialForm(provider: adminApi.IntegrationProvider, account?: adminApi.IntegrationAccount): FormState {
  const saved = new Map((account?.credentials ?? []).map((c) => [c.name, c]));
  const credentials: Values = {};
  for (const f of provider.credentials) credentials[f.name] = f.secret ? "" : (saved.get(f.name)?.value ?? "");
  const settings: Values = {};
  for (const f of provider.settings) {
    const v = account?.settings?.[f.name];
    settings[f.name] = v === undefined ? (f.kind === "boolean" ? "false" : "") : asText(v);
  }
  return {
    label: account?.label ?? provider.name,
    mode: account?.mode ?? provider.modes[provider.modes.length - 1] ?? "live",
    credentials,
    settings,
  };
}

function convert(field: adminApi.IntegrationField, raw: string): unknown {
  if (field.kind === "boolean") return raw === "true";
  if (field.kind === "number") return raw.trim() === "" ? "" : Number(raw);
  return raw;
}

/**
 * The request body. A new account sends every filled field; an existing one sends only what
 * changed. An empty secret is never sent, so the saved one is kept.
 */
export function toPayload(
  provider: adminApi.IntegrationProvider,
  form: FormState,
  account?: adminApi.IntegrationAccount,
): adminApi.IntegrationAccountWriteRequest {
  const initial = account ? initialForm(provider, account) : undefined;
  const credentials: Record<string, unknown> = {};
  for (const f of provider.credentials) {
    const raw = form.credentials[f.name] ?? "";
    if (f.secret) {
      if (raw !== "") credentials[f.name] = raw;
      continue;
    }
    if (!initial || initial.credentials[f.name] !== raw) credentials[f.name] = convert(f, raw);
  }
  const settings: Record<string, unknown> = {};
  for (const f of provider.settings) {
    const raw = form.settings[f.name] ?? "";
    if (!initial || initial.settings[f.name] !== raw) settings[f.name] = convert(f, raw);
  }
  const body: adminApi.IntegrationAccountWriteRequest = {};
  if (!account) body.provider = provider.code;
  if (!initial || initial.label !== form.label) body.label = form.label;
  if (!initial || initial.mode !== form.mode) body.mode = form.mode as adminApi.ModeEnum;
  if (Object.keys(credentials).length) body.credentials = credentials;
  if (Object.keys(settings).length) body.settings = settings;
  return body;
}

/** "credentials.api_key" style server errors, keyed for the form. */
export function errorMap(fields: Record<string, string[]>): Record<string, string> {
  return Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, v.join(" ")]));
}

/** What a secret field's hint says. */
export function secretHint(account: adminApi.IntegrationAccount | undefined, name: string, help: string): string {
  const saved = account?.credentials.find((c) => c.name === name);
  if (saved?.set) return `Saved${saved.hint ? ` (${saved.hint})` : ""}. Leave empty to keep it.`;
  return help;
}

export type RatesForm = { delivery_postcode: string; weight_g: string; cod: boolean; value: string };

export const emptyRates: RatesForm = { delivery_postcode: "", weight_g: "", cod: false, value: "" };

/** Body for "Check rates": empty weight uses the account's default parcel. */
export function ratesPayload(f: RatesForm): adminApi.CourierRatesRequestRequest {
  const weight = f.weight_g.trim();
  return {
    delivery_postcode: f.delivery_postcode.trim(),
    weight_g: weight === "" ? null : Number(weight),
    cod: f.cod,
    value: f.value.trim(),
  };
}

export function deliveryText(rate: Pick<adminApi.CourierRate, "estimated_days" | "etd">): string {
  if (rate.estimated_days == null) return rate.etd || "—";
  const days = `${rate.estimated_days} day${rate.estimated_days === 1 ? "" : "s"}`;
  return rate.etd ? `${days} (by ${rate.etd})` : days;
}
