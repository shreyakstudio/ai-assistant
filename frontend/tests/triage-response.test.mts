// Internal triage fields are removed before the answer reaches the browser
// (lib/triage-response.ts).
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  removeInternalTriageFields,
  withoutInternalTriageFields,
} from "../lib/triage-response";

const BACKEND_ANSWER = {
  category: "Payment Issues",
  priority: "High",
  summary: "Customer was charged twice.",
  suggested_response: "I'm sorry you were charged twice.",
  assigned_team: "Payments Support",
  routing_method: "ai_agent",
  tools_used: ["get_support_team", "get_priority_guidance"],
  sources: [{ title: "Payment Policy", filename: "payment_policy.md", label: "Fictional sample policy" }],
  policy_status: "found",
  ticket_id: 12,
  conversation_id: 3,
};

const KEPT = { ...BACKEND_ANSWER } as Record<string, unknown>;
delete KEPT.routing_method;
delete KEPT.tools_used;

function backendResponse(body: string, status = 200) {
  return new Response(body, {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}

test("internal fields are removed and every useful field is kept", () => {
  assert.deepEqual(removeInternalTriageFields(BACKEND_ANSWER), KEPT);
});

test("agent_tool_calls is removed too", () => {
  assert.deepEqual(
    removeInternalTriageFields({ category: "Technical Issues", agent_tool_calls: [{ name: "x" }] }),
    { category: "Technical Issues" }
  );
});

test("the original object is not changed", () => {
  const data = { ...BACKEND_ANSWER };
  removeInternalTriageFields(data);
  assert.equal(data.routing_method, "ai_agent");
});

test("values that are not objects are returned as they are", () => {
  assert.equal(removeInternalTriageFields(null), null);
  assert.deepEqual(removeInternalTriageFields([1, 2]), [1, 2]);
  assert.equal(removeInternalTriageFields("text"), "text");
});

test("a successful proxy answer has no internal fields, same status and headers", async () => {
  const response = await withoutInternalTriageFields(backendResponse(JSON.stringify(BACKEND_ANSWER)));
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("content-type"), "application/json");
  assert.equal(response.headers.get("cache-control"), "no-store");
  const body = await response.text();
  assert.deepEqual(JSON.parse(body), KEPT);
  assert.doesNotMatch(body, /routing_method|tools_used|get_support_team|ai_agent/);
});

test("error answers pass through unchanged", async () => {
  const original = backendResponse(JSON.stringify({ detail: "Too many requests." }), 429);
  const response = await withoutInternalTriageFields(original);
  assert.equal(response, original);
  assert.equal(response.status, 429);
});

test("an unreadable successful answer becomes a generic 502", async () => {
  const response = await withoutInternalTriageFields(backendResponse("not json"));
  assert.equal(response.status, 502);
  assert.deepEqual(await response.json(), {
    detail: "The support service returned an invalid response.",
  });
});
