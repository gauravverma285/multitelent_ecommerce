/** Gift cards admin helpers (display and early checks; the server decides). */

export type IssueForm = {
  amount: string;
  recipient_name: string;
  recipient_email: string;
  sender_name: string;
  message: string;
  send_on: string; // yyyy-mm-dd, empty = now
  note: string;
};

export const EMPTY_ISSUE: IssueForm = { amount: "", recipient_name: "", recipient_email: "", sender_name: "", message: "", send_on: "", note: "" };

export function rupees(v: string | number | null | undefined): string {
  return `₹${Number(v ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** The first problem with the issue form, or null. */
export function issueProblem(f: IssueForm, today: string): string | null {
  const amount = Number(f.amount);
  if (!f.amount.trim() || !Number.isFinite(amount) || amount < 1 || amount > 100000) return "Enter an amount from ₹1 to ₹1,00,000.";
  if (f.recipient_email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(f.recipient_email.trim())) return "Enter a valid recipient email, or leave it empty.";
  if (f.send_on) {
    if (!f.recipient_email.trim()) return "A send date needs the recipient's email.";
    if (f.send_on < today) return "The send date has passed.";
  }
  return null;
}

/** The request body: empty fields are left out; a send date is sent at 9 am that day. */
export function issueBody(f: IssueForm, today: string) {
  const body: Record<string, string> = { amount: f.amount.trim() };
  for (const k of ["recipient_name", "recipient_email", "sender_name", "message", "note"] as const) {
    if (f[k].trim()) body[k] = f[k].trim();
  }
  if (f.send_on && f.send_on > today) body.send_at = f.send_on;
  return body;
}

/** What happens to the email after issuing. */
export function sendText(f: IssueForm, today: string): string {
  if (!f.recipient_email.trim()) return "No email was sent: give the code to the customer yourself.";
  if (f.send_on && f.send_on > today) return `It will be emailed to ${f.recipient_email.trim()} on ${f.send_on}.`;
  return `It has been emailed to ${f.recipient_email.trim()}.`;
}

export function adjustProblem(amount: string, note: string, balance: number): string | null {
  const v = Number(amount);
  if (!amount.trim() || !Number.isFinite(v) || v === 0) return "Enter an amount to add, or a negative amount to remove.";
  if (!note.trim()) return "Give a reason.";
  if (balance + v < 0) return `The card has only ${rupees(balance)}.`;
  return null;
}

export const STATUS_TONE: Record<string, "success" | "neutral" | "danger"> = { active: "success", disabled: "danger", expired: "neutral" };

export type RulesForm = {
  validity_months: string;
  sell_online: boolean;
  preset_amounts: string; // "500, 1000, 2000"
  allow_custom: boolean;
  custom_min: string;
  custom_max: string;
};

type Rules = { validity_months: number; sell_online: boolean; preset_amounts: string[]; allow_custom: boolean; custom_min: string; custom_max: string };

const plain = (v: string | number) => String(Number(v));

export function toRulesForm(s: Rules): RulesForm {
  return {
    validity_months: String(s.validity_months),
    sell_online: s.sell_online,
    preset_amounts: s.preset_amounts.map(plain).join(", "),
    allow_custom: s.allow_custom,
    custom_min: plain(s.custom_min),
    custom_max: plain(s.custom_max),
  };
}

export function parsePresets(raw: string): number[] | null {
  const parts = raw.split(",").map((p) => p.trim()).filter(Boolean);
  const values = parts.map(Number);
  if (values.some((v) => !Number.isFinite(v) || v < 1 || v > 100000) || values.length > 6) return null;
  return values;
}

export function rulesProblem(f: RulesForm): string | null {
  const presets = parsePresets(f.preset_amounts);
  if (presets === null) return "Give up to 6 amounts from ₹1 to ₹1,00,000, separated by commas.";
  if (f.allow_custom && Number(f.custom_min) > Number(f.custom_max)) return "The largest other amount must be at least the smallest.";
  if (f.sell_online && !presets.length && !f.allow_custom) return "Offer at least one amount, or allow another amount.";
  return null;
}

export function rulesBody(f: RulesForm) {
  return {
    validity_months: Number(f.validity_months),
    sell_online: f.sell_online,
    preset_amounts: (parsePresets(f.preset_amounts) ?? []).map(String),
    allow_custom: f.allow_custom,
    ...(f.allow_custom ? { custom_min: f.custom_min.trim(), custom_max: f.custom_max.trim() } : {}),
  };
}
