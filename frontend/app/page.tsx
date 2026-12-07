
"use client";

import { useState } from "react";
import ReactMarkdown from "react-markdown";

type TriageResult = {
  category: string;
  priority: "Low" | "Medium" | "High";
  summary: string;
  suggested_response: string;
  assigned_team: string;
  routing_method: string;
  tools_used: string[];
};

export default function Home() {
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<TriageResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const sendMessage = async () => {
    if (!message.trim() || loading) return;

    const userMessage = message.trim();

    setLoading(true);
    setError("");
    setResult(null);
    setMessage("");

    try {
      const res = await fetch("http://127.0.0.1:8000/triage", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ message: userMessage }),
      });

      const data = await res.json();

      if (!res.ok) {
        throw new Error(data.detail || "Unable to process the issue.");
      }

      setResult(data);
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

        <textarea
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="Describe the customer's support issue..."
          rows={4}
          className="mb-4 w-full rounded-xl border p-4 outline-none focus:ring-2 focus:ring-blue-500"
        />

        <button
          onClick={sendMessage}
          disabled={loading || !message.trim()}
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
            </div>

          </section>
        )}
      </div>
    </main>
  );
}
