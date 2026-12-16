"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";

// The browser only talks to this app's own server routes. They check the
// signed-in session and forward the request to the FastAPI backend with
// a short-lived signed token. The backend address and secret never
// reach the browser.
const API_BASE = "/api/backend";

// Same limit as MAX_MESSAGE_CHARS in the backend (main.py)
const MAX_MESSAGE_CHARS = 4000;

// The product this assistant supports. Worded as "Support for Sakhi AI",
// which does not claim an official affiliation.
const SAKHI_CHAT_URL = "https://www.trysakhi.com/chat";
const SIGN_IN_PATH = "/api/auth/signin";

type Source = {
  title: string;
  filename: string;
  label: string;
};

type TriageResult = {
  category: string;
  priority: "Low" | "Medium" | "High";
  summary: string;
  suggested_response: string;
  assigned_team: string;
  ticket_id: number | null;
  conversation_id: number | null;
  sources: Source[];
  policy_status: "found" | "no_relevant_policy" | "unavailable";
};

type ConversationSummary = {
  id: number;
  title: string | null;
  updated_at: string;
};

type ConversationDetails = {
  id: number;
  title: string | null;
  messages: { id: number; role: "user" | "assistant"; content: string }[];
  tickets: {
    id: number;
    category: string;
    priority: string;
    assigned_team: string;
  }[];
};

class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function readJson<T>(res: Response): Promise<T> {
  let data: { detail?: unknown } | null = null;

  try {
    data = await res.json();
  } catch {
    // Not JSON (for example a proxy error page)
  }

  if (!res.ok) {
    const detail = typeof data?.detail === "string" ? data.detail : "";
    throw new ApiError(detail || "Something went wrong.", res.status);
  }

  return data as T;
}

type AuthProblem = "expired" | "forbidden" | null;

export default function TriageApp({
  email,
  signOutAction,
}: {
  email: string;
  signOutAction: () => Promise<void>;
}) {
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<TriageResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const [activeConversation, setActiveConversation] =
    useState<ConversationDetails | null>(null);
  const [authProblem, setAuthProblem] = useState<AuthProblem>(null);

  // The id of the last message that did not succeed. Sending the same
  // message again reuses it, so the backend returns the first result
  // instead of creating a second ticket (for example after a timeout).
  const unfinishedRequest = useRef<{ key: string; id: string } | null>(null);

  // 401: the session ended. 403: the email is no longer approved.
  const handleError = useCallback((err: unknown, fallback: string) => {
    if (err instanceof ApiError && err.status === 401) {
      setAuthProblem("expired");
    } else if (err instanceof ApiError && err.status === 403) {
      setAuthProblem("forbidden");
    } else {
      setError(err instanceof Error ? err.message : fallback);
    }
  }, []);

  const loadConversations = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/conversations`);
      setConversations(await readJson<ConversationSummary[]>(res));
      setHistoryLoaded(true);
    } catch (err) {
      handleError(err, "Unable to load history.");
    }
  }, [handleError]);

  // The history of the signed-in staff member is shown straight away
  useEffect(() => {
    const load = async () => {
      await loadConversations();
    };
    load();
  }, [loadConversations]);

  const openConversation = async (conversationId: number) => {
    setError("");

    try {
      const res = await fetch(`${API_BASE}/conversations/${conversationId}`);
      setActiveConversation(await readJson<ConversationDetails>(res));
      setResult(null);
    } catch (err) {
      handleError(err, "Unable to load the conversation.");
    }
  };

  // Start fresh: the next message is sent without a conversation_id,
  // so no earlier messages are used as memory.
  const startNewConversation = () => {
    setActiveConversation(null);
    setResult(null);
    setError("");
    setMessage("");
  };

  const sendMessage = async () => {
    if (!message.trim() || loading) return;

    const userMessage = message.trim();
    const conversationId = activeConversation?.id ?? null;

    const key = `${conversationId ?? "new"}:${userMessage}`;
    if (unfinishedRequest.current?.key !== key) {
      unfinishedRequest.current = { key, id: crypto.randomUUID() };
    }
    const requestId = unfinishedRequest.current.id;

    setLoading(true);
    setError("");
    setResult(null);

    try {
      const res = await fetch(`${API_BASE}/triage`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          message: userMessage,
          conversation_id: conversationId,
          request_id: requestId,
        }),
      });

      const data = await readJson<TriageResult>(res);
      unfinishedRequest.current = null;
      setMessage("");
      setResult(data);

      // Show the updated conversation and history list
      if (data.conversation_id) {
        await openConversation(data.conversation_id);
        setResult(data);
      }
      await loadConversations();
    } catch (err) {
      // The typed message is kept, so it can be sent again
      handleError(err, "Unable to connect to the AI service.");
    } finally {
      setLoading(false);
    }
  };

  const priorityStyle = {
    Low: "bg-green-100 text-green-800",
    Medium: "bg-yellow-100 text-yellow-800",
    High: "bg-red-100 text-red-800",
  };

  const showWelcome = !activeConversation && !result;

  return (
    <main className="min-h-screen bg-linear-to-b from-violet-50 via-slate-50 to-slate-50 px-4 py-8 sm:px-6">
      <div className="mx-auto max-w-3xl rounded-2xl border border-violet-100 bg-white p-6 shadow-sm sm:p-8">

        {/* Brand header */}
        <header className="mb-6 flex flex-col gap-4 border-b border-slate-100 pb-6 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3">
            <div
              aria-hidden="true"
              className="flex h-11 w-11 items-center justify-center rounded-xl bg-violet-600 text-lg font-bold text-white"
            >
              S
            </div>
            <div>
              <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
                Sakhi AI
              </h1>
              <p className="text-sm text-slate-500">Intelligent Support Assistant</p>
            </div>
          </div>
          <span className="self-start rounded-full bg-violet-50 px-3 py-1 text-xs font-medium text-violet-700 ring-1 ring-violet-200 sm:self-center">
            Support for Sakhi AI
          </span>
        </header>

        {/* Signed-in staff member */}
        <div className="mb-6 flex flex-col gap-3 rounded-xl bg-slate-50 p-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-slate-700">
            Signed in as <span className="font-semibold text-slate-900">{email}</span>
            <span className="block text-xs text-slate-500">
              Your conversations are only visible to your account.
            </span>
          </p>
          <form action={signOutAction}>
            <button
              type="submit"
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-300"
            >
              Sign out
            </button>
          </form>
        </div>

        {/* Welcome: shown until a conversation is opened or a result arrives */}
        {showWelcome && (
          <section className="mb-6 rounded-xl border border-violet-100 bg-violet-50/60 p-5">
            <h2 className="text-base font-semibold text-slate-900">
              Welcome to Support for Sakhi AI
            </h2>
            <p className="mt-2 text-sm leading-6 text-slate-600">
              This assistant helps you submit customer support queries for{" "}
              <a
                href={SAKHI_CHAT_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="font-medium text-violet-700 underline decoration-violet-300 underline-offset-2 hover:text-violet-800"
              >
                Sakhi AI
              </a>
              . Describe the issue below: it is categorized, prioritized and
              routed to the right support team, with a suggested response you
              can review before replying.
            </p>
          </section>
        )}

        {authProblem && (
          <div className="mb-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
            {authProblem === "expired" ? (
              <>
                Your session has expired.{" "}
                {/* A plain GET form: a full page load of the Auth.js sign-in route */}
                <form method="get" action={SIGN_IN_PATH} className="inline">
                  <input type="hidden" name="callbackUrl" value="/" />
                  <button type="submit" className="font-semibold underline">
                    Sign in again
                  </button>
                </form>{" "}
                to continue. Your typed message has been kept.
              </>
            ) : (
              <>
                Your account is no longer approved to use this tool. Please
                contact an administrator, or sign out.
              </>
            )}
          </div>
        )}

        {/* Conversation history */}
        {historyLoaded && (
          <div className="mb-6 rounded-xl border border-slate-200 p-4">
            <div className="mb-3 flex items-center justify-between gap-3">
              <h2 className="font-semibold text-slate-900">
                Conversation History
              </h2>
              <button
                onClick={startNewConversation}
                className="rounded-lg border border-violet-200 bg-white px-3 py-1.5 text-sm font-medium text-violet-700 transition hover:bg-violet-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-300"
              >
                New Conversation
              </button>
            </div>

            {conversations.length === 0 ? (
              <p className="text-sm text-slate-500">No conversations yet.</p>
            ) : (
              <ul className="max-h-48 space-y-2 overflow-y-auto">
                {conversations.map((conversation) => (
                  <li key={conversation.id}>
                    <button
                      onClick={() => openConversation(conversation.id)}
                      className={`w-full rounded-lg px-3 py-2 text-left text-sm transition hover:bg-violet-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-300 ${
                        activeConversation?.id === conversation.id
                          ? "bg-violet-100 font-semibold text-violet-900"
                          : "bg-slate-50 text-slate-700"
                      }`}
                    >
                      {conversation.title || `Conversation ${conversation.id}`}
                      <span className="block text-xs font-normal text-slate-500">
                        Last activity:{" "}
                        {new Date(conversation.updated_at).toLocaleString()}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {/* Active conversation */}
        {activeConversation && (
          <div className="mb-6 rounded-xl border border-slate-200 p-4">
            <h2 className="mb-3 font-semibold text-slate-900">
              Current conversation:{" "}
              {activeConversation.title || `#${activeConversation.id}`}
            </h2>

            <div className="max-h-72 space-y-3 overflow-y-auto">
              {activeConversation.messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`whitespace-pre-line rounded-xl p-3 text-sm ${
                    msg.role === "user"
                      ? "ml-8 bg-violet-600 text-white"
                      : "mr-8 bg-slate-100 text-slate-800"
                  }`}
                >
                  <p className="mb-1 text-xs font-semibold opacity-80">
                    {msg.role === "user" ? "Customer" : "Triage Agent"}
                  </p>
                  {msg.content}
                </div>
              ))}
            </div>

            <p className="mt-3 text-xs text-slate-500">
              Tickets in this conversation:{" "}
              {activeConversation.tickets
                .map((t) => `#${t.id} ${t.category} (${t.priority})`)
                .join(", ") || "none"}
            </p>
          </div>
        )}

        <div className="mb-4">
          <div className="mb-2 flex items-baseline justify-between gap-3">
            <label htmlFor="support-query" className="text-sm font-medium text-slate-700">
              {activeConversation ? "Follow-up message" : "Support query"}
            </label>
            <span className="text-xs text-slate-400">
              {message.length} / {MAX_MESSAGE_CHARS}
            </span>
          </div>

          {/*
            Explicit colours: dark text on a white field, grey placeholder.
            The field must not inherit the page text colour.
          */}
          <textarea
            id="support-query"
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            placeholder={
              activeConversation
                ? "Continue this conversation..."
                : "Describe the customer's support issue..."
            }
            rows={4}
            maxLength={MAX_MESSAGE_CHARS}
            className="block w-full resize-y rounded-xl border border-slate-300 bg-white p-4 text-base leading-6 text-slate-900 caret-violet-600 shadow-sm outline-none transition placeholder:text-slate-400 focus:border-violet-500 focus:ring-4 focus:ring-violet-100 disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-slate-500"
          />
        </div>

        <button
          onClick={sendMessage}
          disabled={loading || !message.trim() || authProblem !== null}
          className="w-full rounded-xl bg-violet-600 px-6 py-3 font-semibold text-white shadow-sm transition hover:bg-violet-700 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-violet-200 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-500 disabled:shadow-none"
        >
          {loading ? "Analyzing issue..." : "Analyze Support Issue"}
        </button>

        {loading && (
          <p className="mt-6 text-center text-sm text-slate-500">
            Analyzing and routing the support request...
          </p>
        )}

        {error && (
          <div className="mt-6 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
            {error}
          </div>
        )}

        {result && (
          <section className="mt-8 space-y-5">

            {/*
              Only the customer-facing reply and the triage outcome are
              shown. Internal processing (routing method, agent tool
              calls, retrieved policy text) is never displayed.
            */}

            {/* 1. The reply the support employee can send */}
            <div className="rounded-xl border border-violet-200 bg-violet-50/40 p-4">
              <h2 className="font-semibold text-slate-900">
                Suggested response to customer
              </h2>
              <p className="mb-3 mt-1 text-xs text-slate-500">
                Review before sending.
              </p>
              <div className="prose prose-sm max-w-none text-slate-800">
                <ReactMarkdown>
                  {result.suggested_response}
                </ReactMarkdown>
              </div>
            </div>

            {/* 2. Internal triage metadata, kept separate from the reply */}
            <div className="rounded-xl border border-slate-200 p-4">
              <h2 className="font-semibold text-slate-900">
                Internal triage
              </h2>
              <p className="mb-3 mt-1 text-xs text-slate-500">
                For the support team only. Not part of the customer reply.
              </p>

              <dl className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-lg bg-slate-50 p-3">
                  <dt className="text-sm text-slate-500">Category</dt>
                  <dd className="mt-1 font-semibold text-slate-900">
                    {result.category}
                  </dd>
                </div>

                <div className="rounded-lg bg-slate-50 p-3">
                  <dt className="text-sm text-slate-500">Priority</dt>
                  <dd className="mt-1">
                    <span
                      className={`inline-block rounded-full px-3 py-0.5 text-sm font-semibold ${priorityStyle[result.priority]}`}
                    >
                      {result.priority}
                    </span>
                  </dd>
                </div>

                <div className="rounded-lg bg-slate-50 p-3">
                  <dt className="text-sm text-slate-500">Assigned team</dt>
                  <dd className="mt-1 font-semibold text-slate-900">
                    {result.assigned_team}
                  </dd>
                </div>

                <div className="rounded-lg bg-slate-50 p-3">
                  <dt className="text-sm text-slate-500">Ticket</dt>
                  <dd className="mt-1 font-semibold text-slate-900">
                    {result.ticket_id ? `#${result.ticket_id} · Created` : "Not created"}
                  </dd>
                </div>

                <div className="rounded-lg bg-slate-50 p-3 sm:col-span-2">
                  <dt className="text-sm text-slate-500">Issue summary</dt>
                  <dd className="mt-1 text-slate-700">{result.summary}</dd>
                </div>
              </dl>
            </div>

            {/* 3. Policy references (document titles only, no retrieved text) */}
            <div className="rounded-xl border border-slate-200 p-4">
              <h2 className="mb-2 font-semibold text-slate-900">
                Policy references
              </h2>

              {result.sources.length > 0 ? (
                <ul className="space-y-2">
                  {result.sources.map((source) => (
                    <li
                      key={source.filename}
                      className="flex flex-wrap items-center gap-2 text-sm text-slate-700"
                    >
                      <span className="font-semibold">{source.title}</span>
                      <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-800">
                        {source.label}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-slate-500">
                  {result.policy_status === "unavailable"
                    ? "The policy lookup was unavailable, so no policy information was used."
                    : "No matching sample policy was found for this issue."}
                </p>
              )}

              <p className="mt-2 text-xs text-slate-500">
                These are fictional sample policies written for this
                internship project, not real company policies.
              </p>
            </div>

          </section>
        )}
      </div>
    </main>
  );
}
