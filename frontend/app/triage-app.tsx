"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { isPriority, type Priority } from "@/lib/conversation-format";

import Composer from "./components/composer";
import ConversationView from "./components/conversation-view";
import HomeView from "./components/home-view";
import { AlertIcon, MenuIcon, PlusIcon } from "./components/icons";
import Sidebar from "./components/sidebar";
import type {
  AuthProblem,
  ConversationDetails,
  ConversationSummary,
  TriageResult,
} from "./components/types";
import { BrandMark, buttonGhost } from "./components/ui";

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
  const [historyFailed, setHistoryFailed] = useState(false);
  const [activeConversation, setActiveConversation] =
    useState<ConversationDetails | null>(null);
  const [authProblem, setAuthProblem] = useState<AuthProblem>(null);

  // Presentation only: the message being sent (shown while waiting), the
  // latest known priority per conversation, and the mobile menu.
  const [submitted, setSubmitted] = useState<{ text: string; baseCount: number } | null>(null);
  const [priorities, setPriorities] = useState<Record<number, Priority>>({});
  const [menuOpen, setMenuOpen] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const mainRef = useRef<HTMLElement>(null);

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
      setHistoryFailed(true);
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

  // Close the mobile menu with Escape
  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen]);

  const rememberPriority = (conversationId: number, priority: unknown) => {
    if (isPriority(priority)) {
      setPriorities((known) => ({ ...known, [conversationId]: priority }));
    }
  };

  const openConversation = async (conversationId: number) => {
    setError("");

    try {
      const res = await fetch(`${API_BASE}/conversations/${conversationId}`);
      const details = await readJson<ConversationDetails>(res);
      setActiveConversation(details);
      setResult(null);
      rememberPriority(details.id, details.tickets.at(-1)?.priority);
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
    setSubmitted({ text: userMessage, baseCount: activeConversation?.messages.length ?? 0 });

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
        rememberPriority(data.conversation_id, data.priority);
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

  // Navigation helpers (they also close the mobile menu)
  const focusComposer = () => requestAnimationFrame(() => textareaRef.current?.focus());

  const newRequest = () => {
    startNewConversation();
    setSubmitted(null);
    setMenuOpen(false);
    focusComposer();
  };

  const selectConversation = (id: number) => {
    setMenuOpen(false);
    setSubmitted(null);
    openConversation(id);
  };

  const applyExample = (text: string) => {
    setMessage(text);
    focusComposer();
  };

  const inConversation = Boolean(activeConversation || result || loading);

  // Each screen starts at the top
  useEffect(() => {
    if (!inConversation) mainRef.current?.scrollTo({ top: 0 });
  }, [inConversation]);
  const canSubmit = !loading && Boolean(message.trim()) && authProblem === null;

  const notices =
    authProblem || error ? (
      <div className="space-y-3">
        {authProblem && (
          <div
            role="alert"
            className="flex gap-3 rounded-2xl border border-honey/60 bg-butter/60 px-4 py-3 text-sm leading-6 text-honey-deep"
          >
            <AlertIcon className="mt-0.5 shrink-0" />
            <p>
              {authProblem === "expired" ? (
                <>
                  Your session has expired.{" "}
                  {/* A plain GET form: a full page load of the Auth.js sign-in route */}
                  <form method="get" action={SIGN_IN_PATH} className="inline">
                    <input type="hidden" name="callbackUrl" value="/" />
                    <button type="submit" className="font-semibold underline underline-offset-2">
                      Sign in again
                    </button>
                  </form>{" "}
                  to continue. Your typed message has been kept.
                </>
              ) : (
                <>
                  Your account is no longer approved to use this tool. Please contact an
                  administrator, or sign out.
                </>
              )}
            </p>
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="flex gap-3 rounded-2xl border border-[#efc4bc] bg-[#fcefec] px-4 py-3 text-sm leading-6 text-[#8a2a1d]"
          >
            <AlertIcon className="mt-0.5 shrink-0" />
            <p>{error}</p>
          </div>
        )}
      </div>
    ) : null;

  const composer = (
    <Composer
      variant={inConversation ? "dock" : "hero"}
      value={message}
      onChange={setMessage}
      onSubmit={sendMessage}
      canSubmit={canSubmit}
      loading={loading}
      maxLength={MAX_MESSAGE_CHARS}
      label={activeConversation ? "Follow-up message" : "Support query"}
      placeholder={
        activeConversation
          ? "Continue this conversation..."
          : "Describe the customer's support issue..."
      }
      textareaRef={textareaRef}
    />
  );

  const sidebarProps = {
    email,
    signOutAction,
    conversations,
    historyLoaded,
    historyFailed,
    activeId: activeConversation?.id ?? null,
    onHome: !inConversation,
    priorities,
    onNewRequest: newRequest,
    onOpenConversation: selectConversation,
  };

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-ivory">
      {/* Desktop sidebar */}
      <aside className="hidden w-[18rem] shrink-0 border-r border-sand/70 bg-cream/70 lg:block">
        <Sidebar {...sidebarProps} />
      </aside>

      {/* Mobile and tablet menu */}
      <div
        className={`fixed inset-0 z-40 lg:hidden ${menuOpen ? "" : "pointer-events-none"}`}
        aria-hidden={!menuOpen}
        inert={!menuOpen}
      >
        <div
          onClick={() => setMenuOpen(false)}
          className={`absolute inset-0 bg-ink/25 backdrop-blur-[2px] transition-opacity duration-300 ${
            menuOpen ? "opacity-100" : "opacity-0"
          }`}
        />
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Menu"
          className={`absolute inset-y-0 left-0 w-[86%] max-w-[19rem] bg-cream shadow-lift transition-transform duration-300 ease-out ${
            menuOpen ? "translate-x-0" : "-translate-x-full"
          }`}
        >
          <Sidebar {...sidebarProps} onClose={() => setMenuOpen(false)} />
        </div>
      </div>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-sand/70 bg-ivory/90 px-3 py-2.5 backdrop-blur lg:hidden">
          <button
            type="button"
            onClick={() => setMenuOpen(true)}
            aria-label="Open menu"
            aria-expanded={menuOpen}
            className={`${buttonGhost} h-10 w-10`}
          >
            <MenuIcon size={20} />
          </button>
          <span className="flex items-center gap-2">
            <BrandMark size={26} />
            <span className="font-serif text-lg text-ink">
              Sakhi <span className="text-sakhi">AI</span>
            </span>
          </span>
          <button
            type="button"
            onClick={newRequest}
            aria-label="New support request"
            className={`${buttonGhost} h-10 w-10`}
          >
            <PlusIcon size={20} />
          </button>
        </header>

        <main ref={mainRef} className="min-h-0 flex-1 overflow-y-auto">
          {inConversation ? (
            <ConversationView
              conversation={activeConversation}
              result={result}
              loading={loading}
              submitted={submitted}
              notices={notices}
            />
          ) : (
            <HomeView
              composer={composer}
              notices={notices}
              sakhiUrl={SAKHI_CHAT_URL}
              conversations={conversations}
              historyLoaded={historyLoaded}
              priorities={priorities}
              onExample={applyExample}
              onOpenConversation={selectConversation}
            />
          )}
        </main>

        {inConversation && (
          <div className="border-t border-sand/60 bg-ivory/95 px-3 pb-3 pt-3 backdrop-blur sm:px-8 sm:pb-5">
            <div className="mx-auto max-w-3xl">{composer}</div>
          </div>
        )}
      </div>
    </div>
  );
}
