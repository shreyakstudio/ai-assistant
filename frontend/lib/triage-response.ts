// Removes internal-only fields from the backend's triage answer before it
// reaches the browser. The backend keeps them (its tests and logs use them);
// the support employee only needs the reply and the triage outcome.

/** How the ticket was routed and which agent tools ran: internal only. */
export const INTERNAL_TRIAGE_FIELDS = [
  "routing_method",
  "tools_used",
  "agent_tool_calls",
] as const;

/** A copy of a triage result without the internal-only fields. */
export function removeInternalTriageFields(data: unknown): unknown {
  if (data === null || typeof data !== "object" || Array.isArray(data)) {
    return data;
  }

  const copy: Record<string, unknown> = { ...(data as Record<string, unknown>) };

  for (const field of INTERNAL_TRIAGE_FIELDS) {
    delete copy[field];
  }

  return copy;
}

/**
 * The proxy's response with internal fields removed from a successful
 * triage answer. Error answers are passed through unchanged.
 */
export async function withoutInternalTriageFields(response: Response): Promise<Response> {
  if (!response.ok) return response;

  let data: unknown;

  try {
    data = await response.json();
  } catch {
    return Response.json(
      { detail: "The support service returned an invalid response." },
      { status: 502, headers: { "Cache-Control": "no-store" } }
    );
  }

  return new Response(JSON.stringify(removeInternalTriageFields(data)), {
    status: response.status,
    headers: response.headers,
  });
}
