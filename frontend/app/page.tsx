"use client";

import { useState } from "react";
import ReactMarkdown from "react-markdown";

type Message = {
  role: "user" | "assistant";
  content: string;
};

export default function Home() {
  const [message, setMessage] = useState("");
const [messages, setMessages] = useState<Message[]>([]);
const [loading, setLoading] = useState(false);
  const sendMessage = async () => {
  if (!message.trim() || loading) return;

  setLoading(true);

    const userMessage = message;

    setMessages((prev) => [
      ...prev,
      { role: "user", content: userMessage },
    ]);

    setMessage("");

    try {
      const res = await fetch("http://127.0.0.1:8000/chat", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          message: userMessage,
        }),
      });

      const data = await res.json();

if (!res.ok) {
  throw new Error(data.detail || "Something went wrong.");
}

setMessages((prev) => [
  ...prev,
  { role: "assistant", content: data.response },
]);
        } catch (error) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: "Unable to connect to the AI service.",
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="min-h-screen bg-gray-100 flex items-center justify-center p-6">
      <div className="w-full max-w-2xl bg-white rounded-2xl shadow-lg p-6">

        <h1 className="text-3xl font-bold text-gray-800 mb-2">
          AI Assistant
        </h1>

        <p className="text-gray-500 mb-6">
          Ask me anything.
        </p>

        <div className="min-h-64 max-h-[500px] overflow-y-auto border rounded-xl p-4 mb-4 bg-gray-50 space-y-4">
          {messages.length === 0 ? (
            <p className="text-gray-400">
              Your conversation will appear here...
            </p>
          ) : (
            messages.map((msg, index) => (
              <div
                key={index}
                className={`p-3 rounded-xl ${
                  msg.role === "user"
                    ? "bg-blue-600 text-white ml-12"
                    : "bg-gray-200 text-gray-800 mr-12"
                }`}
              >
                <p className="text-sm font-semibold mb-1">
                  {msg.role === "user" ? "You" : "AI Assistant"}
                </p>

               <ReactMarkdown>
  {msg.content}
</ReactMarkdown>
              </div>
            ))
          )}
          {loading && (
            <div className="bg-gray-200 text-gray-800 mr-12 p-3 rounded-xl">
              <p className="text-sm font-semibold mb-1">
                AI Assistant
              </p>
              <p>Thinking...</p>
            </div>
          )}

        </div>

        <div className="flex gap-3">
          <input
            type="text"
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                sendMessage();
              }
            }}
            placeholder="Type your message..."
            className="flex-1 border rounded-xl px-4 py-3 outline-none focus:ring-2 focus:ring-blue-500"
          />

         <button
  onClick={sendMessage}
  disabled={loading}
  className="bg-blue-600 text-white px-6 py-3 rounded-xl hover:bg-blue-700 disabled:bg-gray-400 disabled:cursor-not-allowed"
>
  {loading ? "Thinking..." : "Send"}
</button> 
        </div>

      </div>
    </main>
  );
}