"use client";

// One AI reply, in a fixed order of importance:
// 1. the suggested response to the customer (easy to read and copy),
// 2. internal triage, clearly marked as support-team-only,
// 3. the issue summary,
// 4. policy references with the fictional-policy disclaimer.
// Internal processing (routing method, agent tools, retrieved policy
// text) is never part of it.

import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";

import { isPriority, type TicketStatus } from "@/lib/conversation-format";

import { BookIcon, CheckIcon, CopyIcon, LockIcon, SparkIcon } from "./icons";
import { PriorityBadge, focusRing } from "./ui";
import type { Source, TriageResult } from "./types";

export type ResponseCardData = {
  suggestedResponse: string;
  category: string;
  priority: string;
  assignedTeam: string;
  ticketId: number | null;
  // "continued" when this reply is a follow-up on an existing ticket
  ticketStatus?: TicketStatus | null;
  summary: string;
  // Optional details the customer gave with the complaint
  contact?: string | null;
  transactionId?: string | null;
  // Only known for a reply produced in this session
  sources?: Source[];
  policyStatus?: TriageResult["policy_status"];
};

function CopyButton({ text }: { text: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
    } catch {
      setState("failed");
    }
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setState("idle"), 2000);
  };

  return (
    <button
      type="button"
      onClick={copy}
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border border-sand bg-white px-3 py-1.5 text-xs font-medium text-ink-soft transition hover:border-parchment hover:bg-cream hover:text-ink ${focusRing}`}
    >
      {state === "copied" ? <CheckIcon size={14} /> : <CopyIcon size={14} />}
      <span aria-live="polite">
        {state === "copied" ? (
          "Copied"
        ) : state === "failed" ? (
          "Copy failed"
        ) : (
          <>
            Copy<span className="hidden sm:inline"> response</span>
          </>
        )}
      </span>
    </button>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] font-medium uppercase tracking-[0.08em] text-stone">{label}</dt>
      <dd className="mt-1 text-sm font-semibold text-ink">{children}</dd>
    </div>
  );
}

export function SakhiAvatar() {
  return (
    <span
      aria-hidden="true"
      className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-sakhi-soft text-sakhi"
    >
      <SparkIcon size={18} />
    </span>
  );
}

export default function ResponseCard({ data }: { data: ResponseCardData }) {
  return (
    <article className="motion-safe:animate-rise overflow-hidden rounded-2xl border border-sand/80 bg-white shadow-soft">
      {/* 1. Customer-facing reply */}
      <div className="px-5 pb-5 pt-5 sm:px-6">
        <header className="flex items-start gap-3">
          <SakhiAvatar />
          <div className="min-w-0 flex-1">
            <h3 className="text-sm font-semibold text-ink">Suggested response to customer</h3>
            <p className="text-xs text-stone">
              AI-generated draft for staff review. Use this response when contacting the customer outside the
              application.
            </p>
          </div>
          <CopyButton text={data.suggestedResponse} />
        </header>

        <div className="mt-4 text-[15.5px] leading-7 text-ink [&_a]:text-sakhi [&_a]:underline [&_li]:mb-1 [&_ol]:mb-3 [&_ol]:list-decimal [&_ol]:pl-5 [&_p:last-child]:mb-0 [&_p]:mb-3 [&_strong]:font-semibold [&_ul]:mb-3 [&_ul]:list-disc [&_ul]:pl-5">
          <ReactMarkdown>{data.suggestedResponse}</ReactMarkdown>
        </div>
      </div>

      {/* 2-4. Internal information, visually separated from the reply */}
      <section
        aria-label="Internal triage, support team only"
        className="border-t border-dashed border-sand bg-cream/70 px-5 py-5 sm:px-6"
      >
        <p className="flex items-center gap-2 text-xs font-semibold text-ink-soft">
          <LockIcon size={14} />
          Internal triage
          <span className="rounded-full bg-white/80 px-2 py-0.5 text-[11px] font-medium text-stone ring-1 ring-sand">
            Support team only
          </span>
        </p>

        <dl className="mt-4 grid grid-cols-2 gap-x-5 gap-y-4 sm:grid-cols-4">
          <Field label="Category">{data.category}</Field>
          <Field label="Priority">
            {isPriority(data.priority) ? <PriorityBadge priority={data.priority} /> : data.priority}
          </Field>
          <Field label="Assigned team">{data.assignedTeam}</Field>
          <Field label="Ticket">
            {data.ticketId ? (
              <span className="inline-flex items-center gap-1.5">
                #{data.ticketId}
                <span className="text-xs font-medium text-stone">
                  · {data.ticketStatus === "continued" ? "Follow-up" : "Created"}
                </span>
              </span>
            ) : (
              <span className="font-medium text-stone">Not created</span>
            )}
          </Field>
        </dl>

        {(data.contact || data.transactionId) && (
          <dl className="mt-4 grid grid-cols-1 gap-x-5 gap-y-4 sm:grid-cols-2">
            <Field label="Customer contact">
              <span className="break-words">{data.contact || "Not provided"}</span>
            </Field>
            <Field label="Transaction / order ID">
              <span className="break-words">{data.transactionId || "Not provided"}</span>
            </Field>
          </dl>
        )}

        {data.summary && (
          <div className="mt-5">
            <h4 className="text-[11px] font-medium uppercase tracking-[0.08em] text-stone">Issue summary</h4>
            <p className="mt-1 text-sm leading-6 text-ink-soft">{data.summary}</p>
          </div>
        )}

        {data.sources && (
          <div className="mt-5">
            <h4 className="text-[11px] font-medium uppercase tracking-[0.08em] text-stone">
              Policy references
            </h4>
            {data.sources.length > 0 ? (
              <ul className="mt-2 flex flex-wrap gap-2">
                {data.sources.map((source) => (
                  <li
                    key={source.filename}
                    className="inline-flex items-center gap-2 rounded-full bg-white px-3 py-1 text-sm text-ink ring-1 ring-sand"
                  >
                    <BookIcon size={14} className="text-stone" />
                    <span className="font-medium">{source.title}</span>
                    <span className="rounded-full bg-butter px-2 py-0.5 text-[11px] font-semibold text-honey-deep">
                      {source.label}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-1 text-sm text-stone">
                {data.policyStatus === "unavailable"
                  ? "The policy lookup was unavailable, so no policy information was used."
                  : "No matching sample policy was found for this issue."}
              </p>
            )}
            <p className="mt-3 text-xs text-stone">
              These are fictional sample policies written for this internship project, not real
              company policies.
            </p>
          </div>
        )}
      </section>
    </article>
  );
}

export function fromTriageResult(result: TriageResult): ResponseCardData {
  return {
    suggestedResponse: result.suggested_response,
    category: result.category,
    priority: result.priority,
    assignedTeam: result.assigned_team,
    ticketId: result.ticket_id,
    ticketStatus: result.ticket_status ?? "created",
    summary: result.summary,
    sources: result.sources,
    policyStatus: result.policy_status,
  };
}
