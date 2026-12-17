// Presentation helpers for the conversation screens. Pure functions, so
// they can be unit tested; they never change any data.

export type Priority = "Low" | "Medium" | "High";

export type TicketInfo = {
  id: number;
  category: string;
  priority: string;
  assigned_team: string;
  summary?: string;
  suggested_response?: string;
  // Optional details the customer gave with the complaint
  contact?: string | null;
  transaction_id?: string | null;
  created_at?: string;
};

export type StoredMessage = {
  id: number;
  role: "user" | "assistant";
  content: string;
  created_at?: string;
};

/** "created": the triage that opened the ticket; "continued": a follow-up on it. */
export type TicketStatus = "created" | "continued";

/** The fields the backend writes into each saved assistant reply. */
export type ParsedReply = {
  category: string;
  priority: string;
  assignedTeam: string;
  summary: string;
  suggestedResponse: string;
};

export type Turn =
  | { kind: "user"; message: StoredMessage }
  | {
      kind: "assistant";
      message: StoredMessage;
      ticket: TicketInfo | null;
      ticketStatus: TicketStatus | null;
      parsed: ParsedReply | null;
    };

export function isPriority(value: unknown): value is Priority {
  return value === "Low" || value === "Medium" || value === "High";
}

/**
 * Reads a saved assistant reply, which the backend writes as
 * "Category: …\nPriority: …\nAssigned team: …\nSummary: …\nSuggested response: …".
 * Returns null for any other text, so it is then shown as written.
 */
export function parseAssistantReply(content: string): ParsedReply | null {
  const match = content.match(
    /^Category: (.*)\nPriority: (.*)\nAssigned team: (.*)\nSummary: ([\s\S]*?)\nSuggested response: ([\s\S]*)$/
  );
  if (!match) return null;
  const [, category, priority, assignedTeam, summary, suggestedResponse] = match;
  return {
    category: category.trim(),
    priority: priority.trim(),
    assignedTeam: assignedTeam.trim(),
    summary: summary.trim(),
    suggestedResponse: suggestedResponse.trim(),
  };
}

function sameInstant(a?: string, b?: string): boolean {
  if (!a || !b) return false;
  const left = new Date(a).getTime();
  return !Number.isNaN(left) && left === new Date(b).getTime();
}

/**
 * The messages of a conversation, each assistant reply paired with its
 * ticket. A conversation's first reply always comes with its first
 * ticket; a follow-up adds a reply but no ticket, so it "continued" the
 * original (first) ticket.
 * - As many replies as tickets: paired in order (each reply created one;
 *   conversations saved before follow-ups kept their ticket).
 * - One ticket: the first reply created it, later replies continued it.
 * - Otherwise (an older conversation that then had a follow-up): a reply
 *   saved in the same transaction as a ticket shares its timestamp and
 *   created it; any other reply continued the original ticket.
 * If none of these can be told, replies are shown without ticket details
 * rather than risk pairing the wrong ones.
 */
export function buildTurns(messages: StoredMessage[], tickets: TicketInfo[]): Turn[] {
  const original = tickets[0] ?? null;
  const replies = messages.filter((m) => m.role === "assistant").length;
  const inOrder = replies === tickets.length;
  const byTime = tickets.length > 1 && tickets.every((ticket) => ticket.created_at);
  let next = 0;

  return messages.map((message): Turn => {
    if (message.role === "user") return { kind: "user", message };
    const parsed = parseAssistantReply(message.content);
    let ticket: TicketInfo | null = null;
    let ticketStatus: TicketStatus | null = null;

    if (inOrder) {
      ticket = tickets[next];
      ticketStatus = "created";
    } else if (tickets.length === 1) {
      ticket = original;
      ticketStatus = next === 0 ? "created" : "continued";
    } else if (byTime) {
      const created = tickets.find((t) => sameInstant(t.created_at, message.created_at));
      ticket = created ?? original;
      ticketStatus = created ? "created" : "continued";
    }
    next += 1;
    return { kind: "assistant", message, ticket, ticketStatus, parsed };
  });
}

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

const DAY_MS = 24 * 60 * 60 * 1000;

/** Whole calendar days between the two dates (0 = same day). */
function daysBetween(earlier: Date, later: Date): number {
  return Math.round((startOfDay(later) - startOfDay(earlier)) / DAY_MS);
}

/** "Just now", "5 min ago", "3 h ago", "Yesterday", "Mon", "12 Dec 2025". */
export function relativeTime(value: string | Date, now: Date = new Date()): string {
  const date = typeof value === "string" ? new Date(value) : value;
  if (Number.isNaN(date.getTime())) return "";

  const seconds = Math.max(0, (now.getTime() - date.getTime()) / 1000);
  const days = daysBetween(date, now);

  if (days <= 0) {
    if (seconds < 60) return "Just now";
    if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
    return `${Math.floor(seconds / 3600)} h ago`;
  }

  if (days === 1) return "Yesterday";
  if (days < 7) return date.toLocaleDateString("en-GB", { weekday: "short" });

  return date.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    ...(date.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
  });
}

export type ConversationGroup<T> = { label: string; items: T[] };

/** Conversations grouped as Today / Yesterday / Previous 7 days / Older, order kept. */
export function groupByRecency<T extends { updated_at: string }>(
  conversations: T[],
  now: Date = new Date()
): ConversationGroup<T>[] {
  const labels = ["Today", "Yesterday", "Previous 7 days", "Older"];
  const groups = labels.map((label) => ({ label, items: [] as T[] }));

  for (const conversation of conversations) {
    const days = daysBetween(new Date(conversation.updated_at), now);
    const index = days <= 0 ? 0 : days === 1 ? 1 : days < 7 ? 2 : 3;
    groups[index].items.push(conversation);
  }

  return groups.filter((group) => group.items.length > 0);
}
