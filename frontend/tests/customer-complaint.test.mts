// The customer complaint screen only forwards the complaint text and only
// receives the reply and ticket reference (lib/customer-complaint.ts).
import assert from "node:assert/strict";
import { test } from "node:test";

import {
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

test("the customer only receives the reply and the ticket reference", async () => {
  const response = await forCustomer(json(BACKEND_ANSWER));
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(await response.json(), {
    suggested_response: "I'm sorry you were charged twice.",
    ticket_id: 12,
  });
});

test("no internal triage detail is in the customer answer", async () => {
  const text = await (await forCustomer(json(BACKEND_ANSWER))).text();
  for (const hidden of ["Payments Support", "High", "Payment Issues", "ai_agent", "payment_policy", "conversation_id"]) {
    assert.ok(!text.includes(hidden), `${hidden} leaked`);
  }
  assert.deepEqual(Object.keys(JSON.parse(text)).sort(), ["suggested_response", "ticket_id"]);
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

test("toCustomerReply keeps only allowed fields", () => {
  assert.deepEqual(toCustomerReply(BACKEND_ANSWER), {
    suggested_response: "I'm sorry you were charged twice.",
    ticket_id: 12,
  });
  assert.equal(toCustomerReply({ ticket_id: 1 }), null);
  assert.deepEqual(toCustomerReply({ suggested_response: "Hi" }), { suggested_response: "Hi", ticket_id: null });
});
