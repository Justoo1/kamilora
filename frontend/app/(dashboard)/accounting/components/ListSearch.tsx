"use client";

import { useEffect, useRef, useState } from "react";

import { Search, X } from "lucide-react";

/**
 * The search box for an accounting list. Types freely and hands the text to
 * the page (which keeps it in the URL via `useUrlFilters`) after a short
 * pause, so the list isn't re-queried on every keystroke. The search runs on
 * the server (`?q=`), across every page — not just the rows on screen.
 */
export function ListSearch({
  value,
  onChange,
  placeholder,
  delay = 300,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  delay?: number;
}) {
  const [text, setText] = useState(value);
  const onChangeRef = useRef(onChange);
  // The last text this box handed to the page — so the URL catching up with
  // it doesn't overwrite what the user has typed since.
  const emitted = useRef(value);

  useEffect(() => {
    onChangeRef.current = onChange;
  }, [onChange]);

  // Follow the URL when it changes from outside (Back, a cleared filter).
  useEffect(() => {
    if (value === emitted.current) return;
    emitted.current = value;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- syncing from the URL
    setText(value);
  }, [value]);

  useEffect(() => {
    if (text === emitted.current) return;
    const timer = setTimeout(() => {
      emitted.current = text;
      onChangeRef.current(text);
    }, delay);
    return () => clearTimeout(timer);
  }, [text, delay]);

  return (
    <div className="relative flex-1 min-w-[180px]">
      <Search
        aria-hidden="true"
        className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground"
      />
      <input
        type="search"
        aria-label={placeholder}
        placeholder={placeholder}
        value={text}
        maxLength={200}
        onChange={(e) => setText(e.target.value)}
        className="w-full rounded-lg border border-border bg-card pl-8 pr-8 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
      />
      {text && (
        <button
          type="button"
          onClick={() => {
            setText("");
            emitted.current = "";
            onChangeRef.current("");
          }}
          aria-label="Clear search"
          title="Clear search"
          className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-muted-foreground hover:text-foreground"
        >
          <X className="size-3.5" />
        </button>
      )}
    </div>
  );
}
