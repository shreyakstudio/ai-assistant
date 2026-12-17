// The customer complaint screen only forwards the complaint text and only
// receives the reply and ticket reference (lib/customer-complaint.ts).
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  CONFIRMATION_HEADING,
  CONFIRMATION_MESSAGE,
  complaintBody,
  customerErrorMessage,
  forCustomer,
  toCustomerReply,
} from "../lib/customer-complaint";

const BACKEND_ANSWER = {
  category: "Payment Issues",
  priority: "High",
  summary: "Customer was charged twice.",
  suggested_response: "I'm sorry you were charged twice.",
  assigned_team: "Payments Support",
  routing_method: "ai_agent",
  tools_used: ["get_support_team"],
  agent_tool_calls: [{ name: "get_support_team" }],
  sources: [{ title: "Payment Policy", filename: "payment_policy.md", label: "Fictional sample policy" }],
  policy_status: "found",
  ticket_id: 12,
  conversation_id: 3,
  ticket_status: "created",
};

const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });

test("the optional contact and transaction ID are forwarded, trimmed", () => {
  assert.equal(
    complaintBody({
      message: "I was charged twice.",
      contact: "  customer@example.com ",
      transaction_id: " TXN12345 ",
      conversation_id: 3,
    }),
    JSON.stringify({
      message: "I was charged twice.",
      contact: "customer@example.com",
      transaction_id: "TXN12345",
    })
  );
});

test("empty or non-text optional details are left out", () => {
  assert.equal(
    complaintBody({ message: "I was charged twice.", contact: "   ", transaction_id: 12345 }),
    JSON.stringify({ message: "I was charged twice." })
  );
});

test("only the complaint text is forwarded", () => {
  assert.equal(
    complaintBody({
      message: "I was charged twice.",
      conversation_id: 3,
      request_id: "x",
      user_email: "someone@example.com",
    }),
    JSON.stringify({ message: "I was charged twice." })
  );
});

test("a request without complaint text is not forwarded", () => {
  for (const data of [null, [], "text", {}, { message: "   " }, { message: 5 }]) {
    assert.equal(complaintBody(data), null);
  }
});

test("the customer only receives the ticket reference", async () => {
  const response = await forCustomer(json(BACKEND_ANSWER));
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(await response.json(), { ticket_id: 12 });
});

test("the staff-only suggested response and internal triage are not sent", async () => {
  const text = await (await forCustomer(json(BACKEND_ANSWER))).text();
  for (const hidden of [
    "suggested_response",
    "I'm sorry you were charged twice.",
    "Payments Support",
    "High",
    "Payment Issues",
    "Customer was charged twice.",
    "ai_agent",
    "payment_policy",
    "conversation_id",
  ]) {
    assert.ok(!text.includes(hidden), `${hidden} leaked`);
  }
  assert.deepEqual(Object.keys(JSON.parse(text)), ["ticket_id"]);
});

test("an answer without a ticket reference is not shown as recorded", async () => {
  const response = await forCustomer(json({ ...BACKEND_ANSWER, ticket_id: null }));
  assert.equal(response.status, 502);
});

test("the customer confirmation wording", () => {
  assert.equal(CONFIRMATION_HEADING, "Thank you. We have received your complaint.");
  assert.equal(
    CONFIRMATION_MESSAGE,
    "Your complaint has been recorded successfully. Our support team will review your issue " +
      "and contact you regarding the next steps. Please keep your ticket reference for future communication."
  );
  // It does not claim that anyone has already reviewed or replied
  assert.doesNotMatch(CONFIRMATION_MESSAGE, /has (been )?(reviewed|replied|resolved)|refund/i);
});

test("backend errors become short generic messages, keeping status and Retry-After", async () => {
  const response = await forCustomer(json({ detail: "Support categories or teams are missing" }, 429, { "Retry-After": "30" }));
  assert.equal(response.status, 429);
  assert.equal(response.headers.get("retry-after"), "30");
  assert.deepEqual(await response.json(), { detail: customerErrorMessage(429) });
});

test("an unreadable successful answer becomes a generic 502", async () => {
  const response = await forCustomer(new Response("not json", { status: 200 }));
  assert.equal(response.status, 502);
  assert.deepEqual(await response.json(), { detail: customerErrorMessage(502) });
});

test("toCustomerReply keeps only the ticket reference", () => {
  assert.deepEqual(toCustomerReply(BACKEND_ANSWER), { ticket_id: 12 });
  assert.equal(toCustomerReply({ suggested_response: "Hi" }), null);
  assert.equal(toCustomerReply({ ticket_id: "12" }), null);
  assert.equal(toCustomerReply({ ticket_id: 1.5 }), null);
  assert.equal(toCustomerReply(null), null);
});
