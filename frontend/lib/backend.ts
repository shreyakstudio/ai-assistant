/**
 * Forwarding from this Next.js server to the FastAPI backend.
 *
 * Every forwarded request:
 * 1. requires a signed-in Auth.js session (else 401),
 * 2. requires the session email to be on STAFF_EMAILS (else 403),
 * 3. gets a new 60-second token signed with BACKEND_JWT_SECRET,
 * 4. is sent to BACKEND_URL with "Authorization: Bearer <token>".
 *
 * BACKEND_URL and BACKEND_JWT_SECRET are server-only settings (no
 * NEXT_PUBLIC_ prefix) and never reach the browser.
 */

import "server-only";

import { auth } from "@/auth";
import { backendSecret, BackendTokenConfigError, signBackendToken } from "@/lib/backend-token";
import { isStaffEmail, normalizeEmail } from "@/lib/staff";

const DEFAULT_BACKEND_URL = "http://127.0.0.1:8000";

// The backend gives a whole triage at most 40 seconds of AI time
// (TRIAGE_TIME_BUDGET_SECONDS in services/ai_service.py). Wait a little
// longer than that, so a request is not abandoned here while the backend
// is still working on it.
const BACKEND_TIMEOUT_MS = 60_000;

function jsonError(status: number, detail: string): Response {
  return Response.json({ detail }, { status });
}

/**
 * The signed-in staff member's email, or an error Response.
 * The email comes only from the server-side session.
 */
export async function requireStaffEmail(): Promise<string | Response> {
  const session = await auth();
  const email = normalizeEmail(session?.user?.email);

  if (!email) {
    return jsonError(401, "Authentication required.");
  }

  // Checked on every request, so removing someone from STAFF_EMAILS
  // takes effect without waiting for their session to expire
  if (!isStaffEmail(email)) {
    return jsonError(403, "Not authorized.");
  }

  return email;
}

/**
 * Reject browser POSTs that come from another website (CSRF), in
 * addition to the SameSite session cookie.
 */
export function isSameOriginRequest(request: Request): boolean {
  const origin = request.headers.get("origin");

  if (!origin) return false;

  // Compare with the host the browser used. request.url can't be used:
  // Next.js fills it with its own hostname (e.g. localhost). Behind a
  // proxy or host such as Vercel, the original host is X-Forwarded-Host.
  // A page on another site cannot set these headers in a browser.
  const host =
    request.headers.get("x-forwarded-host")?.split(",")[0].trim() ||
    request.headers.get("host");

  try {
    return host !== null && new URL(origin).host === host;
  } catch {
    // "null" or a malformed Origin
    return false;
  }
}

/** Send a request to FastAPI as the signed-in staff member. */
export async function forwardToBackend(
  path: string,
  init: { method: "GET" | "POST"; body?: string } = { method: "GET" }
): Promise<Response> {
  const staff = await requireStaffEmail();

  if (staff instanceof Response) return staff;

  let token: string;

  try {
    token = await signBackendToken(staff, backendSecret());
  } catch (error) {
    // Log the setting name only, never a secret
    console.error(
      "Backend token error:",
      error instanceof BackendTokenConfigError ? error.message : "signing failed"
    );
    return jsonError(500, "Authentication is not configured.");
  }

  const baseUrl = process.env.BACKEND_URL || DEFAULT_BACKEND_URL;

  let response: Response;

  try {
    response = await fetch(new URL(path, baseUrl), {
      method: init.method,
      body: init.body,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(init.body ? { "Content-Type": "application/json" } : {}),
      },
      cache: "no-store",
      signal: AbortSignal.timeout(BACKEND_TIMEOUT_MS),
    });
  } catch (error) {
    const timedOut = error instanceof Error && error.name === "TimeoutError";
    console.error("Backend request failed:", timedOut ? "timeout" : "unreachable");

    return timedOut
      ? jsonError(504, "The support service took too long to respond.")
      : jsonError(502, "The support service is unavailable.");
  }

  // Pass the backend's JSON answer and status code through unchanged
  // (its error messages are already generic). Anything that is not JSON
  // is replaced, so backend internals are never shown.
  const contentType = response.headers.get("content-type") ?? "";

  if (!contentType.includes("application/json")) {
    return jsonError(502, "The support service returned an invalid response.");
  }

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
  };

  // Tells the browser how long to wait after a rate limit (429)
  const retryAfter = response.headers.get("retry-after");
  if (retryAfter && /^\d{1,5}$/.test(retryAfter)) {
    headers["Retry-After"] = retryAfter;
  }

  return new Response(await response.text(), { status: response.status, headers });
}
