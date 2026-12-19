import type { NextRequest } from "next/server";

import { normalizeCode, refCookie } from "@/lib/referrals";

/** A referral link: remember the code for 30 days, then go to sign-up with it filled in.
 * The server checks the code when the account is created; an unknown code is ignored. */
export async function GET(request: NextRequest, { params }: { params: Promise<{ code: string }> }) {
  const code = normalizeCode((await params).code);
  if (!code) return new Response(null, { status: 307, headers: { Location: "/register" } });
  const proto = request.headers.get("x-forwarded-proto") ?? new URL(request.url).protocol.replace(":", "");
  return new Response(null, {
    status: 307,
    headers: {
      Location: `/register?ref=${code}`,
      "Set-Cookie": refCookie(code, proto === "https"),
      "Cache-Control": "no-store",
    },
  });
}
