"use client";

// The message box. The same controlled field is used on the home screen
// ("hero") and under a conversation ("dock"); only its look changes.

import type { RefObject } from "react";

import { SendIcon } from "./icons";
import { buttonPrimary } from "./ui";

type ComposerProps = {
  variant: "hero" | "dock";
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  canSubmit: boolean;
  loading: boolean;
  maxLength: number;
  label: string;
  placeholder: string;
  textareaRef?: RefObject<HTMLTextAreaElement | null>;
};

export default function Composer({
  variant,
  value,
  onChange,
  onSubmit,
  canSubmit,
  loading,
  maxLength,
  label,
  placeholder,
  textareaRef,
}: ComposerProps) {
  const hero = variant === "hero";
  const nearLimit = value.length > maxLength * 0.9;

  return (
    <div className="rounded-[1.4rem] border border-sand bg-white shadow-soft transition focus-within:border-sakhi/40 focus-within:shadow-lift">
      <label
        htmlFor="support-query"
        className={hero ? "block px-5 pt-4 text-xs font-semibold uppercase tracking-[0.08em] text-stone" : "sr-only"}
      >
        {label}
      </label>

      {/*
        Explicit colours: dark text on a white field, grey placeholder.
        The field must never inherit a page text colour.
      */}
      <textarea
        id="support-query"
        ref={textareaRef}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          // Enter adds a new line; Ctrl/Cmd + Enter sends
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && canSubmit) {
            e.preventDefault();
            onSubmit();
          }
        }}
        placeholder={placeholder}
        rows={hero ? 4 : 2}
        maxLength={maxLength}
        className={`block w-full resize-none bg-transparent text-base leading-7 text-ink caret-sakhi outline-none placeholder:text-stone/70 field-sizing-content disabled:cursor-not-allowed disabled:text-stone ${
          hero ? "min-h-32 max-h-80 px-5 pb-2 pt-2" : "min-h-14 max-h-56 px-5 pb-1 pt-4"
        }`}
      />

      <div className="flex items-center justify-between gap-3 px-3 pb-3 pl-5">
        <p className="flex items-center gap-3 text-xs text-stone">
          <span className={nearLimit ? "font-semibold text-[#93281b]" : undefined}>
            {value.length} / {maxLength}
          </span>
          <span className="hidden sm:inline" aria-hidden="true">
            ·
          </span>
          <span className="hidden sm:inline">
            <kbd className="font-sans">Ctrl</kbd>/<kbd className="font-sans">⌘</kbd> +{" "}
            <kbd className="font-sans">Enter</kbd> to send
          </span>
        </p>

        <button
          type="button"
          onClick={onSubmit}
          disabled={!canSubmit}
          className={`${buttonPrimary} ${hero ? "px-5 py-2.5 text-sm" : "px-4 py-2 text-sm"}`}
        >
          {loading ? (
            <>
              <span
                aria-hidden="true"
                className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-r-transparent"
              />
              Analyzing…
            </>
          ) : (
            <>
              {hero ? "Analyze support issue" : "Send follow-up"}
              <SendIcon size={15} />
            </>
          )}
        </button>
      </div>
    </div>
  );
}
