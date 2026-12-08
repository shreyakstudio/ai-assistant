// GET /api/backend/conversations/<id> -> FastAPI GET /conversations/<id>
// The backend answers 404 unless the conversation belongs to the
// signed-in staff member.

import { forwardToBackend } from "@/lib/backend";

export async function GET(
  _request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;

  // Only a positive whole number may be put into the backend URL
  if (!/^[1-9][0-9]{0,17}$/.test(id)) {
    return Response.json({ detail: "Conversation not found." }, { status: 404 });
  }

  return forwardToBackend(`/conversations/${id}`);
}
