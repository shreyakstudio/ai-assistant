// POST /api/backend/triage -> FastAPI POST /triage (as the signed-in staff member)

import { forwardToBackend, isSameOriginRequest, requireStaffEmail } from "@/lib/backend";
import { withoutInternalTriageFields } from "@/lib/triage-response";

const MAX_BODY_BYTES = 20_000;

export async function POST(request: Request) {
  if (!isSameOriginRequest(request)) {
    return Response.json({ detail: "Forbidden." }, { status: 403 });
  }

  if (!request.headers.get("content-type")?.includes("application/json")) {
    return Response.json({ detail: "Expected JSON." }, { status: 415 });
  }

  // Check the session before reading the body
  const staff = await requireStaffEmail();
  if (staff instanceof Response) return staff;

  const body = await request.text();

  if (body.length > MAX_BODY_BYTES) {
    return Response.json({ detail: "The message is too long." }, { status: 413 });
  }

  // The body is passed on as-is: FastAPI validates it and rejects any
  // user_email field. The user's identity is only in the signed token.
  // Internal-only fields (routing method, agent tools) are removed from
  // the answer, so they never reach the browser.
  return withoutInternalTriageFields(
    await forwardToBackend("/triage", { method: "POST", body })
  );
}
