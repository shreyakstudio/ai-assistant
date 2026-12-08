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
  routing_method: string;
  tools_used: string[];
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

  return (
    <main className="min-h-screen bg-gray-100 p-6">
      <div className="mx-auto max-w-3xl rounded-2xl bg-white p-6 shadow-lg">

        <h1 className="mb-2 text-3xl font-bold text-gray-800">
          Intelligent Support Triage Agent
        </h1>

        <p className="mb-6 text-gray-500">
          Submit a customer support issue to classify, prioritize,
          and route it to the appropriate support team.
        </p>

        {/* Signed-in staff member */}
        <div className="mb-6 flex flex-col gap-3 rounded-xl bg-gray-50 p-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-gray-700">
            Signed in as <span className="font-semibold">{email}</span>
            <span className="block text-xs text-gray-500">
              Your conversations are only visible to your account.
            </span>
          </p>
          <form action={signOutAction}>
            <button
              type="submit"
              className="rounded-xl border border-gray-400 px-4 py-2 text-sm font-semibold text-gray-700 hover:bg-gray-100"
            >
              Sign out
            </button>
          </form>
        </div>

        {authProblem && (
          <div className="mb-6 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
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
          <div className="mb-6 rounded-xl border p-4">
            <div className="mb-3 flex items-center justify-between gap-3">
              <h2 className="font-semibold text-gray-800">
                Conversation History
              </h2>
              <button
                onClick={startNewConversation}
                className="rounded-lg bg-gray-800 px-3 py-1.5 text-sm font-semibold text-white hover:bg-gray-700"
              >
                New Conversation
              </button>
            </div>

            {conversations.length === 0 ? (
              <p className="text-sm text-gray-500">No conversations yet.</p>
            ) : (
              <ul className="max-h-48 space-y-2 overflow-y-auto">
                {conversations.map((conversation) => (
                  <li key={conversation.id}>
                    <button
                      onClick={() => openConversation(conversation.id)}
                      className={`w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-blue-50 ${
                        activeConversation?.id === conversation.id
                          ? "bg-blue-100 font-semibold text-blue-900"
                          : "bg-gray-50 text-gray-700"
                      }`}
                    >
                      {conversation.title || `Conversation ${conversation.id}`}
                      <span className="block text-xs font-normal text-gray-500">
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
          <div className="mb-6 rounded-xl border p-4">
            <h2 className="mb-3 font-semibold text-gray-800">
              Current conversation:{" "}
              {activeConversation.title || `#${activeConversation.id}`}
            </h2>

            <div className="max-h-72 space-y-3 overflow-y-auto">
              {activeConversation.messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`whitespace-pre-line rounded-xl p-3 text-sm ${
                    msg.role === "user"
                      ? "ml-8 bg-blue-600 text-white"
                      : "mr-8 bg-gray-100 text-gray-800"
                  }`}
                >
                  <p className="mb-1 text-xs font-semibold opacity-80">
                    {msg.role === "user" ? "Customer" : "Triage Agent"}
                  </p>
                  {msg.content}
                </div>
              ))}
            </div>

            <p className="mt-3 text-xs text-gray-500">
              Tickets in this conversation:{" "}
              {activeConversation.tickets
                .map((t) => `#${t.id} ${t.category} (${t.priority})`)
                .join(", ") || "none"}
            </p>
          </div>
        )}

        <textarea
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder={
            activeConversation
              ? "Continue this conversation..."
              : "Describe the customer's support issue..."
          }
          rows={4}
          maxLength={MAX_MESSAGE_CHARS}
          className="mb-4 w-full rounded-xl border p-4 outline-none focus:ring-2 focus:ring-blue-500"
        />

        <button
          onClick={sendMessage}
          disabled={loading || !message.trim() || authProblem !== null}
          className="w-full rounded-xl bg-blue-600 px-6 py-3 font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-gray-400"
        >
          {loading ? "Analyzing issue..." : "Analyze Support Issue"}
        </button>

        {loading && (
          <p className="mt-6 text-center text-gray-500">
            Analyzing and routing the support request...
          </p>
        )}

        {error && (
          <div className="mt-6 rounded-xl bg-red-50 p-4 text-red-700">
            {error}
          </div>
        )}

        {result && (
          <section className="mt-8 space-y-5">

            <h2 className="text-2xl font-bold text-gray-800">
              Triage Results
            </h2>

            <div className="grid gap-4 sm:grid-cols-2">

              <div className="rounded-xl bg-gray-50 p-4">
                <p className="text-sm text-gray-500">Category</p>
                <p className="mt-1 font-semibold text-gray-800">
                  {result.category}
                </p>
              </div>

              <div className="rounded-xl bg-gray-50 p-4">
                <p className="text-sm text-gray-500">Priority</p>
                <span
                  className={`mt-2 inline-block rounded-full px-3 py-1 text-sm font-semibold ${priorityStyle[result.priority]}`}
                >
                  {result.priority}
                </span>
              </div>

              <div className="rounded-xl bg-gray-50 p-4 sm:col-span-2">
                <p className="text-sm text-gray-500">Assigned Support Team</p>
                <p className="mt-1 font-semibold text-gray-800">
                  {result.assigned_team}
                </p>
              </div>

            </div>

            <div className="rounded-xl border p-4">
              <h3 className="mb-2 font-semibold text-gray-800">
                Issue Summary
              </h3>
              <p className="text-gray-700">{result.summary}</p>
            </div>

            <div className="rounded-xl border p-4">
              <h3 className="mb-2 font-semibold text-gray-800">
                Suggested Response
              </h3>
              <div className="prose prose-sm max-w-none text-gray-700">
                <ReactMarkdown>
                  {result.suggested_response}
                </ReactMarkdown>
              </div>
            </div>

            {/* Policy sources (RAG) */}
            <div className="rounded-xl border p-4">
              <h3 className="mb-2 font-semibold text-gray-800">
                Policy Sources Used
              </h3>

              {result.sources.length > 0 ? (
                <ul className="space-y-2">
                  {result.sources.map((source) => (
                    <li
                      key={source.filename}
                      className="flex flex-wrap items-center gap-2 text-sm text-gray-700"
                    >
                      <span className="font-semibold">{source.title}</span>
                      <span className="text-gray-500">({source.filename})</span>
                      <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-800">
                        {source.label}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-gray-500">
                  {result.policy_status === "unavailable"
                    ? "The policy lookup was unavailable, so no policy information was used."
                    : "No matching sample policy was found for this issue."}
                </p>
              )}

              <p className="mt-2 text-xs text-gray-500">
                These are fictional sample policies written for this
                internship project, not real company policies.
              </p>
            </div>

            <div className="rounded-xl bg-gray-50 p-4">
              <h3 className="mb-2 font-semibold text-gray-800">
                Agent Execution Details
              </h3>

              <p className="text-sm text-gray-600">
                Routing Method: {result.routing_method}
              </p>

              <p className="mt-1 text-sm text-gray-600">
                Tools Used: {result.tools_used.length
                  ? result.tools_used.join(", ")
                  : "Python fallback (no agent tools recorded)"}
              </p>

              {result.ticket_id && (
                <p className="mt-1 text-sm text-gray-600">
                  Ticket #{result.ticket_id} saved in conversation #
                  {result.conversation_id}
                </p>
              )}
            </div>

          </section>
        )}
      </div>
    </main>
  );
}
