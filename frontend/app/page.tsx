"use client";

import { useState } from "react";
import ReactMarkdown from "react-markdown";

const API_URL = "http://127.0.0.1:8000";

// Email is only used to identify a user in this local prototype.
// It is NOT authentication and does not protect anyone's data.
const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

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

async function readJson(res: Response) {
  const data = await res.json();

  if (!res.ok) {
    const detail = typeof data.detail === "string" ? data.detail : "";
    throw new Error(detail || "Something went wrong.");
  }

  return data;
}

export default function Home() {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<TriageResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const [activeConversation, setActiveConversation] =
    useState<ConversationDetails | null>(null);

  const cleanEmail = email.trim().toLowerCase();
  const emailIsValid = EMAIL_PATTERN.test(cleanEmail);

  const loadConversations = async () => {
    if (!emailIsValid) return;

    setError("");

    try {
      const res = await fetch(
        `${API_URL}/conversations?user_email=${encodeURIComponent(cleanEmail)}`
      );
      setConversations(await readJson(res));
      setHistoryLoaded(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load history.");
    }
  };

  const openConversation = async (conversationId: number) => {
    setError("");

    try {
      const res = await fetch(
        `${API_URL}/conversations/${conversationId}` +
          `?user_email=${encodeURIComponent(cleanEmail)}`
      );
      setActiveConversation(await readJson(res));
      setResult(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Unable to load the conversation."
      );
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

  const changeEmail = (value: string) => {
    // A conversation belongs to one email, so switching email
    // also leaves the current conversation.
    setEmail(value);
    setActiveConversation(null);
    setConversations([]);
    setHistoryLoaded(false);
    setResult(null);
  };

  const sendMessage = async () => {
    if (!message.trim() || !emailIsValid || loading) return;

    const userMessage = message.trim();

    setLoading(true);
    setError("");
    setResult(null);
    setMessage("");

    try {
      const res = await fetch(`${API_URL}/triage`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          message: userMessage,
          user_email: cleanEmail,
          conversation_id: activeConversation?.id ?? null,
        }),
      });

      const data: TriageResult = await readJson(res);
      setResult(data);

      // Show the updated conversation and history list
      if (data.conversation_id) {
        await openConversation(data.conversation_id);
        setResult(data);
      }
      await loadConversations();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to connect to the AI service."
      );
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

        {/* Email (identification only) */}
        <div className="mb-6 rounded-xl bg-gray-50 p-4">
          <label htmlFor="email" className="text-sm font-semibold text-gray-700">
            Your email
          </label>

          <div className="mt-2 flex flex-col gap-3 sm:flex-row">
            <input
              id="email"
              type="email"
              value={email}
              onChange={(e) => changeEmail(e.target.value)}
              placeholder="you@example.com"
              className="flex-1 rounded-xl border bg-white px-4 py-2 outline-none focus:ring-2 focus:ring-blue-500"
            />
            <button
              onClick={loadConversations}
              disabled={!emailIsValid}
              className="rounded-xl border border-blue-600 px-4 py-2 font-semibold text-blue-600 hover:bg-blue-50 disabled:cursor-not-allowed disabled:border-gray-300 disabled:text-gray-400"
            >
              Show my conversations
            </button>
          </div>

          <p className="mt-2 text-xs text-gray-500">
            Your email is only used to group your conversations in this local
            prototype. It is not a login (not authentication) and does not
            protect your data: anyone who enters the same email can see these
            conversations.
          </p>
        </div>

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
          className="mb-4 w-full rounded-xl border p-4 outline-none focus:ring-2 focus:ring-blue-500"
        />

        <button
          onClick={sendMessage}
          disabled={loading || !message.trim() || !emailIsValid}
          className="w-full rounded-xl bg-blue-600 px-6 py-3 font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-gray-400"
        >
          {loading ? "Analyzing issue..." : "Analyze Support Issue"}
        </button>

        {!emailIsValid && (
          <p className="mt-2 text-center text-xs text-gray-500">
            Enter a valid email above to analyze an issue.
          </p>
        )}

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
