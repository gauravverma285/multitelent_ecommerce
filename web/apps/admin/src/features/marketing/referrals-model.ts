/** Pure helpers for the Referrals screen (unit tested). They only explain the store's own
 * settings back to staff; the server decides every reward. */

export type Reward = "none" | "percent" | "amount" | "points";

export type ReferralForm = {
  friend_reward: Reward;
  friend_reward_value: string;
  friend_min_order: string;
  referrer_reward: Reward;
  referrer_reward_value: string;
  min_order_value: string;
  monthly_cap: string;
  coupon_days: string;
  review_required: boolean;
};

export const REFERRAL_FIELDS: (keyof ReferralForm)[] = [
  "friend_reward",
  "friend_reward_value",
  "friend_min_order",
  "referrer_reward",
  "referrer_reward_value",
  "min_order_value",
  "monthly_cap",
  "coupon_days",
  "review_required",
];

type Settings = Record<Exclude<keyof ReferralForm, "review_required">, string | number> & { review_required: boolean };

export function toForm(s: Settings): ReferralForm {
  return {
    friend_reward: s.friend_reward as Reward,
    friend_reward_value: String(s.friend_reward_value),
    friend_min_order: String(s.friend_min_order),
    referrer_reward: s.referrer_reward as Reward,
    referrer_reward_value: String(s.referrer_reward_value),
    min_order_value: String(s.min_order_value),
    monthly_cap: String(s.monthly_cap),
    coupon_days: String(s.coupon_days),
    review_required: s.review_required,
  };
}

/** Only the fields that changed (so saving one field never rewrites the others). */
export function changed(initial: ReferralForm, form: ReferralForm): Partial<ReferralForm> {
  const out: Record<string, string | boolean> = {};
  for (const k of REFERRAL_FIELDS) {
    const a = initial[k];
    const b = form[k];
    if (typeof b === "string" && typeof a === "string") {
      if (b.trim() !== a.trim()) out[k] = b.trim();
    } else if (a !== b) out[k] = b;
  }
  return out as Partial<ReferralForm>;
}

const rupees = (v: string) => `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

/** "10% off", "₹100 off", "50 points", or "" for nothing / not a number. */
export function rewardText(kind: Reward, value: string): string {
  const n = Number(value);
  if (kind === "none" || !Number.isFinite(n) || n <= 0) return "";
  if (kind === "percent") return `${n}% off`;
  if (kind === "amount") return `${rupees(value)} off`;
  return `${Math.trunc(n)} loyalty points`;
}

/** A paragraph for staff: what the current settings mean. */
export function explain(f: ReferralForm): string {
  const friend = rewardText(f.friend_reward, f.friend_reward_value);
  const mine = rewardText(f.referrer_reward, f.referrer_reward_value);
  const parts: string[] = [];
  if (friend) {
    const min = Number(f.friend_min_order) > 0 && f.friend_reward !== "points" ? ` of ${rupees(f.friend_min_order)} or more` : "";
    parts.push(f.friend_reward === "points" ? `An invited friend gets ${friend} when they verify their email.` : `An invited friend gets ${friend} their first order${min}.`);
  } else {
    parts.push("Invited friends get nothing.");
  }
  if (mine) {
    const min = Number(f.min_order_value) > 0 ? ` (at least ${rupees(f.min_order_value)} of items)` : "";
    const review = f.review_required ? ", after staff approve it" : "";
    parts.push(`The customer who invited them gets ${mine} once that friend's first order${min} has passed the return window${review}.`);
  } else {
    parts.push("The customer who invites gets nothing.");
  }
  const cap = Number(f.monthly_cap);
  if (cap > 0) parts.push(`At most ${cap} reward${cap === 1 ? "" : "s"} a month per customer.`);
  return parts.join(" ");
}

/** Client-side check before refusing; the server checks again. */
export function refuseProblem(reason: string): string | null {
  return reason.trim() ? null : "Give a reason; it is kept with the referral.";
}
