import { NextResponse, type NextRequest } from "next/server";

import { rewritePath, surfaceForHost } from "./lib/host";

/**
 * Routes each request to the Super Admin or Tenant Admin route group based on
 * the Host header. This is routing only - authorization is enforced by the API.
 */
export function proxy(request: NextRequest) {
  const surface = surfaceForHost(request.headers.get("host"));
  const target = rewritePath(surface, request.nextUrl.pathname);
  if (target === null) {
    return new NextResponse("Not found", { status: 404 });
  }
  const url = request.nextUrl.clone();
  url.pathname = target;
  const response = NextResponse.rewrite(url);
  response.headers.set("x-admin-surface", surface);
  return response;
}

export const config = {
  // Skip Next internals and static files.
  // "/" is listed explicitly: the catch-all pattern does not match the basePath root (/admin).
  matcher: ["/", "/((?!_next/|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)"],
};
