// The customer complaint screen (/customer) sends a complaint to the same
// backend POST /triage as the staff dashboard. These helpers make sure that:
// - only the complaint text and the optional contact and transaction ID
//   are forwarded (always a new ticket; a customer cannot continue or
//   read any staff conversation), and
// - only the ticket reference comes back. The AI-generated suggested
//   response is a draft for staff (who contact the customer outside the
//   application), so it is not sent to the customer's browser, and nor
//   are category, priority, assigned team, summary, policy sources or
//   any other internal triage details.

/** The only field of a triage answer that the customer screen receives. */
export const CUSTOMER_FIELDS = ["ticket_id"] as const;

export type CustomerReply = {
  ticket_id: number;
};

/** Optional details the customer can add; saved with the ticket for staff. */
export const OPTIONAL_DETAILS = ["contact", "transaction_id"] as const;

/** Longest accepted value of each optional detail (same as the backend). */
export const DETAIL_MAX_LENGTH = { contact: 200, transaction_id: 100 } as const;

/**
 * The body to forward to POST /triage: { message } plus any non-empty
 * optional details (contact, transaction_id), or null if the request has
 * no complaint text. Every other field is dropped. Length and content are
 * validated by the backend, as for the staff dashboard.
 */
export function complaintBody(data: unknown): string | null {
  if (data === null || typeof data !== "object" || Array.isArray(data)) return null;
  const fields = data as Record<string, unknown>;
  const message = fields.message;
  if (typeof message !== "string" || !message.trim()) return null;

  const body: Record<string, string> = { message };
  for (const name of OPTIONAL_DETAILS) {
    const value = fields[name];
    if (typeof value === "string" && value.trim()) body[name] = value.trim();
  }
  return JSON.stringify(body);
}

/** Only the customer-visible field of a triage answer (an allowlist). */
export function toCustomerReply(data: unknown): CustomerReply | null {
  if (data === null || typeof data !== "object" || Array.isArray(data)) return null;
  const ticketId = (data as Record<string, unknown>).ticket_id;
  if (typeof ticketId !== "number" || !Number.isInteger(ticketId)) return null;
  return { ticket_id: ticketId };
}

/** The fixed acknowledgement shown after a complaint is recorded. */
export const CONFIRMATION_HEADING = "Thank you. We have received your complaint.";
export const CONFIRMATION_MESSAGE =
  "Your complaint has been recorded successfully. Our support team will " +
  "review your issue and contact you regarding the next steps. Please keep " +
  "your ticket reference for future communication.";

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
