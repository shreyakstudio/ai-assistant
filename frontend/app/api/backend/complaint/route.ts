// POST /api/backend/complaint -> FastAPI POST /triage, for the customer
// complaint screen (/customer).
//
// Same protection as /api/backend/triage: same-origin check, signed-in
// session on STAFF_EMAILS, a 60-second signed token for the backend. The
// backend runs its existing classification, routing, RAG, ticket creation
// and reply. Only the complaint text and the optional contact and
// transaction ID are forwarded, and only the ticket reference is
// returned (lib/customer-complaint.ts).

import { forwardToBackend, isSameOriginRequest, requireStaffEmail } from "@/lib/backend";
import { complaintBody, forCustomer } from "@/lib/customer-complaint";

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

  const text = await request.text();

  if (text.length > MAX_BODY_BYTES) {
    return Response.json({ detail: "The message is too long." }, { status: 413 });
  }

  let body: string | null = null;
  try {
    body = complaintBody(JSON.parse(text));
  } catch {
    body = null;
  }

  if (!body) {
    return Response.json({ detail: "Please describe your issue." }, { status: 422 });
  }

  return forCustomer(await forwardToBackend("/triage", { method: "POST", body }));
}
