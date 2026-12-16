"use client";

// Navigation: brand, new request, workspace link, grouped conversation
// history and the signed-in staff member. Used as the desktop sidebar and
// inside the mobile drawer.

import { groupByRecency, relativeTime, type Priority } from "@/lib/conversation-format";

import { ChatIcon, CloseIcon, HomeIcon, LogoutIcon, PlusIcon } from "./icons";
import { PriorityDot, Wordmark, buttonGhost, buttonPrimary, focusRing } from "./ui";
import type { ConversationSummary } from "./types";

type SidebarProps = {
  email: string;
  signOutAction: () => Promise<void>;
  conversations: ConversationSummary[];
  historyLoaded: boolean;
  historyFailed: boolean;
  activeId: number | null;
  onHome: boolean;
  priorities: Record<number, Priority>;
  onNewRequest: () => void;
  onOpenConversation: (id: number) => void;
  onClose?: () => void;
};

export default function Sidebar({
  email,
  signOutAction,
  conversations,
  historyLoaded,
  historyFailed,
  activeId,
  onHome,
  priorities,
  onNewRequest,
  onOpenConversation,
  onClose,
}: SidebarProps) {
  const groups = groupByRecency(conversations);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between px-5 pb-5 pt-6">
        <Wordmark />
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close menu"
            className={`${buttonGhost} h-9 w-9`}
          >
            <CloseIcon />
          </button>
        )}
      </div>

      <div className="px-4">
        <button
          type="button"
          onClick={onNewRequest}
          className={`${buttonPrimary} w-full px-4 py-2.5 text-sm`}
        >
          <PlusIcon size={16} />
          New support request
        </button>
      </div>

      <nav aria-label="Main" className="mt-5 min-h-0 flex-1 overflow-y-auto px-3 pb-4">
        <button
          type="button"
          onClick={onNewRequest}
          aria-current={onHome ? "page" : undefined}
          className={`flex w-full items-center gap-3 rounded-xl px-3 py-2 text-sm transition ${focusRing} ${
            onHome ? "bg-white font-semibold text-ink shadow-soft" : "text-ink-soft hover:bg-parchment/50"
          }`}
        >
          <HomeIcon size={17} />
          Workspace
        </button>

        <h2 className="mb-1 mt-6 flex items-center gap-2 px-3 text-[11px] font-semibold uppercase tracking-[0.1em] text-stone">
          <ChatIcon size={14} />
          Conversations
        </h2>

        {!historyLoaded && !historyFailed && (
          <ul aria-label="Loading conversations" className="space-y-2 px-3 pt-2">
            {[0, 1, 2].map((i) => (
              <li key={i} className="h-9 rounded-lg bg-parchment/60 motion-safe:animate-shimmer" />
            ))}
          </ul>
        )}

        {historyFailed && !historyLoaded && (
          <p className="px-3 pt-2 text-sm text-stone">History could not be loaded.</p>
        )}

        {historyLoaded && conversations.length === 0 && (
          <p className="px-3 pt-2 text-sm leading-6 text-stone">
            No conversations yet. Your requests will appear here.
          </p>
        )}

        {groups.map((group) => (
          <div key={group.label} className="mt-3">
            <h3 className="px-3 pb-1 text-xs font-medium text-stone">{group.label}</h3>
            <ul className="space-y-0.5">
              {group.items.map((conversation) => {
                const active = conversation.id === activeId;
                const priority = priorities[conversation.id];
                return (
                  <li key={conversation.id}>
                    <button
                      type="button"
                      onClick={() => onOpenConversation(conversation.id)}
                      aria-current={active ? "true" : undefined}
                      className={`relative flex w-full items-center gap-2.5 rounded-xl py-2 pl-3 pr-2.5 text-left text-sm transition ${focusRing} ${
                        active
                          ? "bg-white font-medium text-ink shadow-soft"
                          : "text-ink-soft hover:bg-parchment/50 hover:text-ink"
                      }`}
                    >
                      {active && (
                        <span
                          aria-hidden="true"
                          className="absolute inset-y-2 left-0 w-[3px] rounded-full bg-honey"
                        />
                      )}
                      <span className="min-w-0 flex-1 truncate">
                        {conversation.title || `Conversation ${conversation.id}`}
                      </span>
                      {priority && <PriorityDot priority={priority} />}
                      <span className="shrink-0 text-[11px] text-stone">
                        {relativeTime(conversation.updated_at)}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      <div className="border-t border-sand/70 px-4 py-4">
        <div className="flex items-center gap-3">
          <span
            aria-hidden="true"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-butter text-sm font-semibold uppercase text-honey-deep"
          >
            {email.charAt(0)}
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-ink" title={email}>
              <span className="sr-only">Signed in as </span>
              {email}
            </p>
            <p className="text-xs text-stone">Private to your account</p>
          </div>
          <form action={signOutAction}>
            <button
              type="submit"
              aria-label="Sign out"
              title="Sign out"
              className={`${buttonGhost} h-9 w-9`}
            >
              <LogoutIcon />
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
