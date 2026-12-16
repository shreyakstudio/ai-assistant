// The customer complaint screen (/customer) sends a complaint to the same
// backend POST /triage as the staff dashboard. These helpers make sure that:
// - only the complaint text is forwarded (always a new ticket; a customer
//   cannot continue or read any staff conversation), and
// - only what a customer may see comes back: the reply and the ticket
//   reference. Category, priority, assigned team, summary, policy sources
//   and other internal triage details never reach the customer's browser.

/** The only fields of a triage answer that the customer screen receives. */
export const CUSTOMER_FIELDS = ["suggested_response", "ticket_id"] as const;

export type CustomerReply = {
  suggested_response: string;
  ticket_id: number | null;
};

/**
 * The body to forward to POST /triage: just { message }, or null if the
 * request has no complaint text. Every other field is dropped. Length and
 * content are validated by the backend, as for the staff dashboard.
 */
export function complaintBody(data: unknown): string | null {
  if (data === null || typeof data !== "object" || Array.isArray(data)) return null;
  const message = (data as Record<string, unknown>).message;
  if (typeof message !== "string" || !message.trim()) return null;
  return JSON.stringify({ message });
}

/** Only the customer-visible fields of a triage answer (an allowlist). */
export function toCustomerReply(data: unknown): CustomerReply | null {
  if (data === null || typeof data !== "object" || Array.isArray(data)) return null;
  const record = data as Record<string, unknown>;
  if (typeof record.suggested_response !== "string") return null;
  return {
    suggested_response: record.suggested_response,
    ticket_id: typeof record.ticket_id === "number" ? record.ticket_id : null,
  };
}

const CUSTOMER_ERRORS: Record<number, string> = {
  401: "Please sign in again.",
  403: "This account cannot submit complaints.",
  422: "Please check your message and try again.",
  429: "Too many requests. Please wait a minute and try again.",
};
const GENERIC_ERROR = "We couldn't submit your complaint. Please try again.";

/** A short message for a failed submission, without backend details. */
export function customerErrorMessage(status: number): string {
  return CUSTOMER_ERRORS[status] ?? GENERIC_ERROR;
}

/**
 * The backend's answer reduced for the customer screen. A failed answer
 * keeps its status but only a short generic message (and Retry-After).
 */
export async function forCustomer(response: Response): Promise<Response> {
  const headers = { "Cache-Control": "no-store" };

  if (!response.ok) {
    const retryAfter = response.headers.get("retry-after");
    return Response.json(
      { detail: customerErrorMessage(response.status) },
      { status: response.status, headers: retryAfter ? { ...headers, "Retry-After": retryAfter } : headers }
    );
  }

  let reply: CustomerReply | null = null;
  try {
    reply = toCustomerReply(await response.json());
  } catch {
    reply = null;
  }

  if (!reply) {
    return Response.json({ detail: GENERIC_ERROR }, { status: 502, headers });
  }

  return Response.json(reply, { status: 200, headers });
}
