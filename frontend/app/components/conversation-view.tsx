"use client";

// A conversation as a chat: customer messages on the right, Sakhi's
// replies on the left as response cards. The newest reply produced in
// this session also shows its policy references.

import { useEffect, useRef, type ReactNode } from "react";

import { buildTurns, isPriority, relativeTime } from "@/lib/conversation-format";

import ResponseCard, { SakhiAvatar, fromTriageResult, type ResponseCardData } from "./response-card";
import { PriorityBadge } from "./ui";
import type { ConversationDetails, TriageResult } from "./types";

type ConversationViewProps = {
  conversation: ConversationDetails | null;
  result: TriageResult | null;
  loading: boolean;
  // The message being sent, and how many messages the conversation had then
  submitted: { text: string; baseCount: number } | null;
  notices: ReactNode;
};

function CustomerBubble({ text, time }: { text: string; time?: string }) {
  return (
    <div className="flex flex-col items-end motion-safe:animate-rise">
      <p className="mb-1.5 mr-1 text-xs text-stone">
        Customer query{time ? ` · ${relativeTime(time)}` : ""}
      </p>
      <div className="max-w-[88%] whitespace-pre-line rounded-2xl rounded-br-md bg-ink px-4 py-3 text-[15px] leading-6 text-ivory shadow-soft sm:max-w-[78%]">
        {text}
      </div>
    </div>
  );
}

function PlainReply({ text }: { text: string }) {
  return (
    <div className="flex items-start gap-3">
      <SakhiAvatar />
      <div className="max-w-[88%] whitespace-pre-line rounded-2xl rounded-tl-md border border-sand/80 bg-white px-4 py-3 text-sm leading-6 text-ink-soft shadow-soft">
        {text}
      </div>
    </div>
  );
}

function Thinking() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex items-start gap-3 motion-safe:animate-rise"
    >
      <SakhiAvatar />
      <div className="w-full max-w-md rounded-2xl rounded-tl-md border border-sand/80 bg-white px-5 py-4 shadow-soft">
        <p className="flex items-center gap-2 text-sm font-medium text-ink">
          Analyzing and routing the support request
          <span className="flex gap-1" aria-hidden="true">
            {[0, 150, 300].map((delay) => (
              <span
                key={delay}
                className="h-1.5 w-1.5 rounded-full bg-sakhi motion-safe:animate-typing"
                style={{ animationDelay: `${delay}ms` }}
              />
            ))}
          </span>
        </p>
        <div className="mt-3 space-y-2" aria-hidden="true">
          <div className="h-2.5 w-11/12 rounded-full bg-parchment motion-safe:animate-shimmer" />
          <div className="h-2.5 w-8/12 rounded-full bg-parchment motion-safe:animate-shimmer" />
        </div>
        <p className="mt-3 text-xs text-stone">This usually takes a few seconds.</p>
      </div>
    </div>
  );
}

export default function ConversationView({
  conversation,
  result,
  loading,
  submitted,
  notices,
}: ConversationViewProps) {
  const endRef = useRef<HTMLDivElement>(null);
  const latestRef = useRef<HTMLDivElement>(null);

  const turns = conversation ? buildTurns(conversation.messages, conversation.tickets) : [];
  const lastReplyIndex = turns.findLastIndex((turn) => turn.kind === "assistant");
  const lastReply = lastReplyIndex >= 0 ? turns[lastReplyIndex] : null;
  const freshResult =
    result && (!conversation || result.conversation_id === conversation.id) ? result : null;
  const submittedText = submitted?.text ?? "";

  // Has the saved conversation been reloaded with the new message yet?
  const grown = conversation
    ? conversation.messages.length > (submitted?.baseCount ?? 0)
    : false;

  // The new result belongs on the newest saved reply, but only once that
  // reply is loaded, never on an older reply. A follow-up keeps the same
  // ticket as the reply before it, so the conversation must also have grown.
  const resultOnLatest = Boolean(
    freshResult &&
      grown &&
      lastReply?.kind === "assistant" &&
      (!lastReply.ticket || lastReply.ticket.id === freshResult.ticket_id)
  );

  // If the conversation could not be reloaded, the result is still shown
  const standalone = Boolean(freshResult && !resultOnLatest && !loading);

  // Still waiting for the reply to appear
  const waiting = loading && !resultOnLatest;
  const showPending = (waiting && !grown) || (standalone && !conversation);

  // Keep the newest activity in view
  useEffect(() => {
    if (waiting) endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [waiting]);

  const resultVisible = resultOnLatest || standalone;
  useEffect(() => {
    if (resultVisible) latestRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [resultVisible]);

  const conversationId = conversation?.id;
  useEffect(() => {
    if (conversationId !== undefined && !result) endRef.current?.scrollIntoView({ block: "end" });
    // Only when another conversation is opened
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId]);

  const tickets = conversation?.tickets ?? [];

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pb-8 pt-6 sm:px-8 sm:pt-10">
      <header className="border-b border-sand/70 pb-5">
        <p className="text-xs font-medium uppercase tracking-[0.1em] text-stone">
          {conversation ? "Conversation" : "New support request"}
        </p>
        <h1 className="mt-1.5 line-clamp-2 font-serif text-2xl leading-snug text-ink sm:text-[1.7rem]">
          {conversation?.title || (conversation ? `Conversation ${conversation.id}` : submittedText || "New request")}
        </h1>
        {tickets.length > 0 && (
          <ul className="mt-3 flex flex-wrap items-center gap-2" aria-label="Tickets in this conversation">
            {tickets.map((ticket) => (
              <li
                key={ticket.id}
                className="inline-flex items-center gap-2 rounded-full bg-white px-2.5 py-1 text-xs text-ink-soft ring-1 ring-sand"
              >
                <span className="font-semibold text-ink">#{ticket.id}</span>
                {ticket.category}
                {isPriority(ticket.priority) && <PriorityBadge priority={ticket.priority} />}
              </li>
            ))}
          </ul>
        )}
      </header>

      <div className="space-y-7 pt-7">
        {turns.map((turn, index) => {
          if (turn.kind === "user") {
            return (
              <CustomerBubble key={turn.message.id} text={turn.message.content} time={turn.message.created_at} />
            );
          }

          const isLatest = index === lastReplyIndex;
          let data: ResponseCardData | null = null;

          if (isLatest && resultOnLatest && freshResult) {
            data = fromTriageResult(freshResult);
          } else if (turn.parsed) {
            // Each reply shows what was saved with it (a follow-up has its
            // own answer, on the conversation's original ticket)
            data = {
              suggestedResponse: turn.parsed.suggestedResponse,
              category: turn.parsed.category,
              priority: turn.parsed.priority,
              assignedTeam: turn.parsed.assignedTeam,
              ticketId: turn.ticket?.id ?? null,
              ticketStatus: turn.ticketStatus,
              summary: turn.parsed.summary,
              contact: turn.ticket?.contact,
              transactionId: turn.ticket?.transaction_id,
            };
          } else if (turn.ticket && turn.ticketStatus === "created") {
            data = {
              suggestedResponse: turn.ticket.suggested_response ?? "",
              category: turn.ticket.category,
              priority: turn.ticket.priority,
              assignedTeam: turn.ticket.assigned_team,
              ticketId: turn.ticket.id,
              ticketStatus: "created",
              summary: turn.ticket.summary ?? "",
              contact: turn.ticket.contact,
              transactionId: turn.ticket.transaction_id,
            };
          }

          return (
            <div
              key={turn.message.id}
              ref={isLatest && resultOnLatest ? latestRef : undefined}
              className="scroll-mt-6"
            >
              {data && data.suggestedResponse ? (
                <ResponseCard data={data} />
              ) : (
                <PlainReply text={turn.message.content} />
              )}
            </div>
          );
        })}

        {/* The message being sent, until the saved conversation shows it */}
        {showPending && submittedText && <CustomerBubble text={submittedText} />}

        {waiting && <Thinking />}

        {standalone && freshResult && (
          <div ref={latestRef} className="scroll-mt-6">
            <ResponseCard data={fromTriageResult(freshResult)} />
          </div>
        )}

        {notices}
        <div ref={endRef} />
      </div>
    </div>
  );
}
