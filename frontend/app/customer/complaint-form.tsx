"use client";

// The customer types a complaint and submits it. The answer shows a fixed
// acknowledgement and the ticket reference only (see
// lib/customer-complaint.ts); the AI's suggested response is for staff.

import { useState, type FormEvent } from "react";

import {
  CONFIRMATION_HEADING,
  CONFIRMATION_MESSAGE,
  customerErrorMessage,
  toCustomerReply,
  type CustomerReply,
} from "@/lib/customer-complaint";

import { buttonPrimary, focusRing } from "../components/ui";

const MAX_LENGTH = 4000;

export default function ComplaintForm() {
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [reply, setReply] = useState<CustomerReply | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending || !message.trim()) return;

    setSending(true);
    setError(null);
    setReply(null);

    try {
      const response = await fetch("/api/backend/complaint", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: message.trim() }),
      });
      const data: unknown = await response.json().catch(() => null);
      const answer = response.ok ? toCustomerReply(data) : null;

      if (answer) {
        setReply(answer);
        setMessage("");
      } else {
        setError(customerErrorMessage(response.ok ? 502 : response.status));
      }
    } catch {
      setError(customerErrorMessage(0));
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="mt-10">
      <h1 className="font-serif text-3xl leading-tight text-ink sm:text-4xl">How can we help you?</h1>

      <form onSubmit={submit} className="mt-6">
        <label htmlFor="complaint" className="sr-only">
          Describe your issue
        </label>
        <textarea
          id="complaint"
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          maxLength={MAX_LENGTH}
          rows={6}
          placeholder="Describe your issue…"
          className={`w-full resize-y rounded-2xl border border-sand bg-white px-4 py-3 text-[15px] leading-6 text-ink shadow-soft placeholder:text-stone ${focusRing}`}
        />
        <div className="mt-4 flex justify-end">
          <button
            type="submit"
            disabled={sending || !message.trim()}
            className={`${buttonPrimary} px-6 py-2.5 text-sm`}
          >
            {sending ? "Submitting…" : "Submit"}
          </button>
        </div>
      </form>

      {error && (
        <p role="alert" className="mt-6 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </p>
      )}

      {reply && (
        <section aria-live="polite" className="mt-8 rounded-3xl border border-sand/80 bg-white p-6 shadow-soft">
          <h2 className="text-base font-semibold text-ink">{CONFIRMATION_HEADING}</h2>
          <p className="mt-1 text-sm text-ink-soft">
            Ticket reference: <span className="font-semibold text-ink">#{reply.ticket_id}</span>
          </p>
          <p className="mt-4 text-[15px] leading-7 text-ink">{CONFIRMATION_MESSAGE}</p>
        </section>
      )}
    </div>
  );
}
