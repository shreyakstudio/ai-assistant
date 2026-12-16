"use client";

// The workspace: a welcoming hero with the request composer, example
// requests, recent conversations and a short "how it works".

import type { ReactNode } from "react";

import { relativeTime, type Priority } from "@/lib/conversation-format";

import { ArrowRightIcon, ChatIcon, ExternalIcon, PenIcon, RouteIcon, SparkIcon } from "./icons";
import { PriorityBadge, focusRing } from "./ui";
import type { ConversationSummary } from "./types";

// Sample requests that fill the message box (nothing is sent until the
// staff member presses the button).
const EXAMPLES = [
  { label: "Charged twice", text: "I was charged twice for my monthly plan this morning. Can you help?" },
  { label: "Locked out", text: "My account is locked and I can't log in even after resetting my password." },
  { label: "App crashing", text: "The app keeps crashing whenever I try to upload a file." },
  { label: "Cancel plan", text: "I want to cancel my subscription at the end of this month." },
];

const STEPS = [
  {
    icon: PenIcon,
    title: "Describe the issue",
    text: "Paste or summarise what the customer wrote.",
  },
  {
    icon: RouteIcon,
    title: "Sakhi triages it",
    text: "Category, priority and the right team, with a ticket.",
  },
  {
    icon: SparkIcon,
    title: "Review and reply",
    text: "Copy the suggested response once you are happy with it.",
  },
];

type HomeViewProps = {
  composer: ReactNode;
  notices: ReactNode;
  sakhiUrl: string;
  conversations: ConversationSummary[];
  historyLoaded: boolean;
  priorities: Record<number, Priority>;
  onExample: (text: string) => void;
  onOpenConversation: (id: number) => void;
};

export default function HomeView({
  composer,
  notices,
  sakhiUrl,
  conversations,
  historyLoaded,
  priorities,
  onExample,
  onOpenConversation,
}: HomeViewProps) {
  const recent = conversations.slice(0, 5);

  return (
    <div className="mx-auto w-full max-w-4xl px-5 pb-16 pt-8 sm:px-8 sm:pt-14">
      <section className="max-w-2xl motion-safe:animate-rise">
        <a
          href={sakhiUrl}
          target="_blank"
          rel="noopener noreferrer"
          className={`inline-flex items-center gap-2 rounded-full bg-white/80 px-3 py-1 text-xs font-medium text-ink-soft ring-1 ring-sand transition hover:text-ink ${focusRing}`}
        >
          <span className="h-1.5 w-1.5 rounded-full bg-honey" aria-hidden="true" />
          Support for Sakhi AI
          <ExternalIcon size={13} className="text-stone" />
          <span className="sr-only">(opens Sakhi AI in a new tab)</span>
        </a>

        <h1 className="mt-5 font-serif text-[2rem] font-normal leading-[1.15] tracking-tight text-ink sm:text-[2.6rem]">
          How can we help a customer{" "}
          <span className="bg-[linear-gradient(transparent_62%,var(--color-butter)_62%)] px-0.5">today?</span>
        </h1>

        <p className="mt-4 max-w-xl text-[15px] leading-7 text-ink-soft">
          Welcome to Support for Sakhi AI. Describe a customer&apos;s issue and it is categorised,
          prioritised and routed to the right support team, with a suggested response you can
          review before replying.
        </p>

        <div className="mt-7">{notices}</div>
        <div className="mt-2">{composer}</div>

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <span className="text-xs text-stone">Try an example:</span>
          {EXAMPLES.map((example) => (
            <button
              key={example.label}
              type="button"
              onClick={() => onExample(example.text)}
              className={`rounded-full border border-sand bg-white/70 px-3 py-1 text-xs font-medium text-ink-soft transition hover:border-parchment hover:bg-white hover:text-ink ${focusRing}`}
            >
              {example.label}
            </button>
          ))}
        </div>
      </section>

      <div className="mt-14 grid gap-10 md:grid-cols-5 md:gap-12">
        <section className="md:col-span-3" aria-labelledby="recent-heading">
          <div className="flex items-baseline justify-between">
            <h2 id="recent-heading" className="font-serif text-xl text-ink">
              Recent conversations
            </h2>
            {conversations.length > recent.length && (
              <span className="text-xs text-stone">
                {conversations.length} in total · see the sidebar
              </span>
            )}
          </div>

          {!historyLoaded ? (
            <div className="mt-4 space-y-2">
              {[0, 1, 2].map((i) => (
                <div key={i} className="h-16 rounded-2xl bg-parchment/50 motion-safe:animate-shimmer" />
              ))}
            </div>
          ) : recent.length === 0 ? (
            <div className="mt-4 rounded-2xl border border-dashed border-sand px-6 py-8 text-center">
              <ChatIcon size={22} className="mx-auto text-stone" />
              <p className="mt-2 text-sm font-medium text-ink">No conversations yet</p>
              <p className="mt-1 text-sm text-stone">
                Your first support request will appear here.
              </p>
            </div>
          ) : (
            <ul className="mt-4 divide-y divide-sand/70 overflow-hidden rounded-2xl border border-sand/80 bg-white shadow-soft">
              {recent.map((conversation) => {
                const priority = priorities[conversation.id];
                return (
                  <li key={conversation.id}>
                    <button
                      type="button"
                      onClick={() => onOpenConversation(conversation.id)}
                      className={`group flex w-full items-center gap-4 px-5 py-4 text-left transition hover:bg-ivory focus-visible:bg-ivory focus-visible:outline-none`}
                    >
                      <span
                        aria-hidden="true"
                        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-cream text-ink-soft"
                      >
                        <ChatIcon size={17} />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-medium text-ink">
                          {conversation.title || `Conversation ${conversation.id}`}
                        </span>
                        <span className="mt-0.5 block text-xs text-stone">
                          {relativeTime(conversation.updated_at)}
                        </span>
                      </span>
                      {priority && <PriorityBadge priority={priority} />}
                      <ArrowRightIcon
                        size={16}
                        className="shrink-0 text-stone transition group-hover:translate-x-0.5 group-hover:text-ink"
                      />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className="md:col-span-2" aria-labelledby="how-heading">
          <h2 id="how-heading" className="font-serif text-xl text-ink">
            How it works
          </h2>
          <ol className="mt-5 space-y-5">
            {STEPS.map((step, index) => (
              <li key={step.title} className="flex gap-4">
                <span
                  aria-hidden="true"
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-butter/80 text-honey-deep"
                >
                  <step.icon size={17} />
                </span>
                <div>
                  <p className="text-sm font-semibold text-ink">
                    <span className="sr-only">Step {index + 1}: </span>
                    {step.title}
                  </p>
                  <p className="mt-0.5 text-sm leading-6 text-stone">{step.text}</p>
                </div>
              </li>
            ))}
          </ol>
          <p className="mt-6 border-t border-sand/70 pt-4 text-xs leading-5 text-stone">
            Responses are suggestions. Nothing is sent to the customer automatically.
          </p>
        </section>
      </div>
    </div>
  );
}
