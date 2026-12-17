import type * as adminApi from "@platform/api-client/admin";

export type EventForm = { enabled: boolean; template: string; language: string; params: string[] };
export type EventsForm = Record<string, EventForm>;

/** The editable copy of the saved events. */
export function eventsForm(events: adminApi.WhatsAppEvents): EventsForm {
  return Object.fromEntries(Object.entries(events).map(([k, e]) => [k, { ...e, params: [...e.params] }]));
}

/** A template choice's value: templates are unique by name and language. */
export const templateKey = (t: { name: string; language: string }) => `${t.name}|${t.language}`;

/**
 * Choosing an approved template sets its language and gives the event exactly as many values as
 * the template's body needs, keeping the ones already chosen.
 */
export function applyTemplate(e: EventForm, t: adminApi.WhatsAppTemplate): EventForm {
  const params = Array.from({ length: t.params }, (_, i) => e.params[i] ?? "");
  return { ...e, template: t.name, language: t.language, params };
}

/** Problems to fix before saving, by event code. */
export function eventProblems(events: EventsForm, templates?: adminApi.WhatsAppTemplate[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [code, e] of Object.entries(events)) {
    if (!e.enabled) continue;
    if (!e.template.trim()) out[code] = "Choose a template.";
    else if (e.params.some((p) => !p)) out[code] = "Choose a value for each placeholder.";
    else if (templates) {
      const t = templates.find((x) => x.name === e.template && x.language === e.language);
      if (t && t.params !== e.params.length) out[code] = `This template needs ${t.params} value${t.params === 1 ? "" : "s"}.`;
    }
  }
  return out;
}

/** What to send: every event, with blank values dropped from disabled ones. */
export function eventsPayload(events: EventsForm): Record<string, adminApi.WhatsAppEventWriteRequest> {
  return Object.fromEntries(
    Object.entries(events).map(([k, e]) => [
      k,
      { enabled: e.enabled, template: e.template.trim(), language: e.language.trim() || "en", params: e.params.filter(Boolean) },
    ]),
  );
}

export function messageTone(status: string): "neutral" | "success" | "warning" | "danger" | "info" {
  if (status === "read" || status === "delivered") return "success";
  if (status === "failed") return "danger";
  if (status === "queued") return "warning";
  return "info";
}
