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
