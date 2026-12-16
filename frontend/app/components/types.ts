// Shapes of the answers from this app's /api/backend routes (unchanged API).

import type { Priority, StoredMessage, TicketInfo, TicketStatus } from "@/lib/conversation-format";

export type Source = {
  title: string;
  filename: string;
  label: string;
};

export type TriageResult = {
  category: string;
  priority: Priority;
  summary: string;
  suggested_response: string;
  assigned_team: string;
  ticket_id: number | null;
  conversation_id: number | null;
  // "created" for a new support request, "continued" for a follow-up
  ticket_status?: TicketStatus;
  sources: Source[];
  policy_status: "found" | "no_relevant_policy" | "unavailable";
};

export type ConversationSummary = {
  id: number;
  title: string | null;
  updated_at: string;
};

export type ConversationDetails = {
  id: number;
  title: string | null;
  updated_at?: string;
  messages: StoredMessage[];
  tickets: TicketInfo[];
};

export type AuthProblem = "expired" | "forbidden" | null;
