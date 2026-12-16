// Presentation helpers for the conversation screens (lib/conversation-format.ts).
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  buildTurns,
  groupByRecency,
  isPriority,
  parseAssistantReply,
  relativeTime,
  type StoredMessage,
  type TicketInfo,
} from "../lib/conversation-format";

const NOW = new Date(2026, 11, 16, 15, 0, 0); // 16 Dec 2026, 15:00 local time

const at = (days: number, hours = 0, minutes = 0) =>
  new Date(NOW.getTime() - ((days * 24 + hours) * 60 + minutes) * 60_000);

const user = (id: number): StoredMessage => ({ id, role: "user", content: `question ${id}` });
const reply = (id: number): StoredMessage => ({ id, role: "assistant", content: `reply ${id}` });
const ticket = (id: number): TicketInfo => ({
  id,
  category: "Payment Issues",
  priority: "High",
  assigned_team: "Payments Support",
});

test("each assistant reply is paired with its ticket, in order", () => {
  const turns = buildTurns([user(1), reply(2), user(3), reply(4)], [ticket(10), ticket(11)]);
  assert.deepEqual(
    turns.map((t) => (t.kind === "assistant" ? t.ticket?.id : "user")),
    ["user", 10, "user", 11]
  );
});

test("replies are not paired when it cannot be told which ticket is whose", () => {
  // Two tickets, three replies and no timestamps
  const turns = buildTurns(
    [user(1), reply(2), user(3), reply(4), user(5), reply(6)],
    [ticket(10), ticket(11)]
  );
  assert.ok(turns.every((t) => t.kind === "user" || (t.ticket === null && t.ticketStatus === null)));
});

test("with one ticket, later replies are follow-ups on it", () => {
  const turns = buildTurns([user(1), reply(2), user(3), reply(4)], [ticket(10)]);
  assert.deepEqual(
    turns.filter((t) => t.kind === "assistant").map((t) => [t.ticket?.id, t.ticketStatus]),
    [
      [10, "created"],
      [10, "continued"],
    ]
  );
});

// Follow-ups: the backend saves a new reply but no new ticket
const T1 = "2026-12-16T10:00:00.123456+00:00";
const T2 = "2026-12-16T10:05:00.654321+00:00";
const saved = (
  id: number,
  created_at: string,
  response: string,
  category = "Payment Issues"
): StoredMessage => ({
  id,
  role: "assistant",
  created_at,
  content:
    `Category: ${category}\nPriority: High\nAssigned team: Payments Support\n` +
    `Summary: Summary ${id}.\nSuggested response: ${response}`,
});
const asked = (id: number, created_at: string): StoredMessage => ({
  id,
  role: "user",
  created_at,
  content: `question ${id}`,
});

test("a follow-up reply continues the original ticket", () => {
  const turns = buildTurns(
    [asked(1, T1), saved(2, T1, "First answer."), asked(3, T2), saved(4, T2, "Second answer.")],
    [{ ...ticket(10), created_at: T1 }]
  );
  const replies = turns.filter((t) => t.kind === "assistant");
  assert.deepEqual(
    replies.map((t) => [t.ticket?.id, t.ticketStatus, t.parsed?.suggestedResponse]),
    [
      [10, "created", "First answer."],
      [10, "continued", "Second answer."],
    ]
  );
});

test("a follow-up continues the ticket even when timestamps are equal", () => {
  const turns = buildTurns(
    [asked(1, T1), saved(2, T1, "A"), asked(3, T1), saved(4, T1, "B")],
    [{ ...ticket(10), created_at: T1 }]
  );
  assert.deepEqual(
    turns.filter((t) => t.kind === "assistant").map((t) => [t.ticket?.id, t.ticketStatus]),
    [
      [10, "created"],
      [10, "continued"],
    ]
  );
});

test("an older two-ticket conversation with a later follow-up is paired by time", () => {
  const T3 = "2026-12-16T10:09:00.000001+00:00";
  const turns = buildTurns(
    [
      asked(1, T1), saved(2, T1, "A"),
      asked(3, T2), saved(4, T2, "B"),
      asked(5, T3), saved(6, T3, "C"),
    ],
    [
      { ...ticket(10), created_at: T1 },
      { ...ticket(11), created_at: T2 },
    ]
  );
  assert.deepEqual(
    turns.filter((t) => t.kind === "assistant").map((t) => [t.ticket?.id, t.ticketStatus]),
    [
      [10, "created"],
      [11, "created"],
      [10, "continued"],
    ]
  );
});

test("saved replies are read back field by field", () => {
  assert.deepEqual(
    parseAssistantReply(
      "Category: Payment Issues\nPriority: High\nAssigned team: Payments Support\n" +
        "Summary: Charged twice.\nSuggested response: Sorry.\n\nWe will refund you."
    ),
    {
      category: "Payment Issues",
      priority: "High",
      assignedTeam: "Payments Support",
      summary: "Charged twice.",
      suggestedResponse: "Sorry.\n\nWe will refund you.",
    }
  );
  assert.equal(parseAssistantReply("Just some text"), null);
});

test("an empty conversation gives no turns", () => {
  assert.deepEqual(buildTurns([], []), []);
});

test("relative times", () => {
  assert.equal(relativeTime(at(0, 0, 0), NOW), "Just now");
  assert.equal(relativeTime(at(0, 0, 5), NOW), "5 min ago");
  assert.equal(relativeTime(at(0, 3), NOW), "3 h ago");
  assert.equal(relativeTime(at(1), NOW), "Yesterday");
  assert.equal(relativeTime(at(3), NOW), at(3).toLocaleDateString("en-GB", { weekday: "short" }));
  assert.equal(relativeTime(new Date(2026, 10, 2), NOW), "2 Nov");
  assert.equal(relativeTime(new Date(2025, 0, 5), NOW), "5 Jan 2025");
});

test("future and invalid dates are handled", () => {
  assert.equal(relativeTime(new Date(NOW.getTime() + 60_000), NOW), "Just now");
  assert.equal(relativeTime("not a date", NOW), "");
});

test("conversations are grouped by recency, keeping their order", () => {
  const list = [
    { id: 1, updated_at: at(0, 1).toISOString() },
    { id: 2, updated_at: at(0, 2).toISOString() },
    { id: 3, updated_at: at(1).toISOString() },
    { id: 4, updated_at: at(4).toISOString() },
    { id: 5, updated_at: at(40).toISOString() },
  ];
  assert.deepEqual(
    groupByRecency(list, NOW).map((g) => [g.label, g.items.map((c) => c.id)]),
    [
      ["Today", [1, 2]],
      ["Yesterday", [3]],
      ["Previous 7 days", [4]],
      ["Older", [5]],
    ]
  );
});

test("empty groups are left out", () => {
  assert.deepEqual(groupByRecency([], NOW), []);
});

test("priority values are recognised", () => {
  assert.ok(isPriority("High"));
  assert.ok(!isPriority("Urgent"));
  assert.ok(!isPriority(undefined));
});
