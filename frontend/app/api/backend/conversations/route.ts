// GET /api/backend/conversations -> FastAPI GET /conversations
// Lists only the signed-in staff member's conversations.

import { forwardToBackend } from "@/lib/backend";

export async function GET() {
  // No query parameters are forwarded: the backend takes the user
  // from the signed token only.
  return forwardToBackend("/conversations");
}
