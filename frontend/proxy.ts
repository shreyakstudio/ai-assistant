/**
 * Next.js Proxy (formerly "middleware"): sends signed-out visitors to the
 * sign-in page before any app page is rendered.
 *
 * This is the first layer only. Every page and every /api/backend route
 * also checks the session and the STAFF_EMAILS allowlist on the server,
 * and FastAPI verifies the signed token on every request.
 */

import { NextResponse } from "next/server";

import { auth } from "@/auth";

export default auth((request) => {
  if (request.auth?.user?.email) {
    return NextResponse.next();
  }

  const { pathname, search } = request.nextUrl;
  const signInUrl = new URL("/api/auth/signin", request.nextUrl.origin);
  signInUrl.searchParams.set("callbackUrl", `${pathname}${search}`);

  return NextResponse.redirect(signInUrl);
});

export const config = {
  // Every page except the Auth.js routes, the API routes (they answer
  // 401 JSON themselves) and static files
  matcher: ["/((?!api/|_next/static|_next/image|favicon.ico).*)"],
};
