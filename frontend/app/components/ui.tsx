// Shared visual building blocks. No hooks, so they work in both server
// and client components.

import type { Priority } from "@/lib/conversation-format";

export const focusRing =
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sakhi/45 focus-visible:ring-offset-2 focus-visible:ring-offset-ivory";

const buttonBase = `inline-flex items-center justify-center gap-2 rounded-full font-medium transition duration-200 disabled:cursor-not-allowed ${focusRing}`;

export const buttonPrimary = `${buttonBase} bg-ink text-ivory shadow-soft hover:bg-ink-soft active:translate-y-px disabled:bg-parchment disabled:text-stone disabled:shadow-none`;

export const buttonSecondary = `${buttonBase} border border-sand bg-white text-ink hover:border-parchment hover:bg-cream`;

export const buttonGhost = `${buttonBase} text-ink-soft hover:bg-parchment/60 hover:text-ink`;

/** The Sakhi mark: an ink tile with a serif "S" and a honey dot. */
export function BrandMark({ size = 36 }: { size?: number }) {
  return (
    <span
      aria-hidden="true"
      className="relative inline-flex shrink-0 items-center justify-center rounded-[30%] bg-ink font-serif text-ivory"
      style={{ width: size, height: size, fontSize: size * 0.55 }}
    >
      S
      <span
        className="absolute rounded-full bg-honey ring-2 ring-ivory"
        style={{ width: size * 0.26, height: size * 0.26, top: -size * 0.06, right: -size * 0.06 }}
      />
    </span>
  );
}

export function Wordmark() {
  return (
    <span className="flex items-center gap-3">
      <BrandMark />
      <span className="leading-tight">
        <span className="block font-serif text-[1.35rem] font-medium tracking-tight text-ink">
          Sakhi <span className="text-sakhi">AI</span>
        </span>
        <span className="block text-xs text-stone">Intelligent Support Assistant</span>
      </span>
    </span>
  );
}

const priorityTone: Record<Priority, { pill: string; dot: string }> = {
  High: { pill: "bg-[#fbe3df] text-[#93281b]", dot: "bg-[#d9503d]" },
  Medium: { pill: "bg-butter text-honey-deep", dot: "bg-honey" },
  Low: { pill: "bg-[#e4efe2] text-[#2c5a36]", dot: "bg-[#5d9a67]" },
};

export function PriorityBadge({ priority }: { priority: Priority }) {
  const tone = priorityTone[priority];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${tone.pill}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${tone.dot}`} />
      {priority}
    </span>
  );
}

export function PriorityDot({ priority }: { priority: Priority }) {
  return (
    <span
      title={`${priority} priority`}
      className={`h-2 w-2 shrink-0 rounded-full ${priorityTone[priority].dot}`}
    >
      <span className="sr-only">{priority} priority</span>
    </span>
  );
}
