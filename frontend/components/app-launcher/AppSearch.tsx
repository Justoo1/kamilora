"use client";

import { useEffect, useRef } from "react";
import { Search } from "lucide-react";

import { cn } from "@/lib/utils";

type AppSearchProps = {
  value: string;
  onChange: (value: string) => void;
  resultCount: number;
};

export function AppSearch({ value, onChange, resultCount }: AppSearchProps) {
  const inputRef = useRef<HTMLInputElement>(null);

  // Focus on "/" keypress
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (
        e.key === "/" &&
        document.activeElement?.tagName !== "INPUT" &&
        document.activeElement?.tagName !== "TEXTAREA"
      ) {
        e.preventDefault();
        inputRef.current?.focus();
      }
      if (e.key === "Escape" && document.activeElement === inputRef.current) {
        onChange("");
        inputRef.current?.blur();
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onChange]);

  return (
    <label
      role="search"
      className={cn(
        "flex h-10 w-75 max-w-full items-center gap-2.5 rounded-xl border border-border bg-card pr-2.5 pl-3.5",
        "text-muted-foreground transition-all duration-200",
        "focus-within:border-primary/50 focus-within:ring-4 focus-within:ring-primary/15",
      )}
    >
      <Search className="size-4.25 shrink-0" aria-hidden />
      <input
        ref={inputRef}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Search apps…"
        aria-label="Search applications"
        className="min-w-0 flex-1 bg-transparent text-sm text-foreground outline-none placeholder:text-muted-foreground/70"
      />
      {value ? (
        <span className="shrink-0 text-xs tabular-nums">
          {resultCount} app{resultCount !== 1 ? "s" : ""}
        </span>
      ) : (
        <kbd className="shrink-0 rounded-md border border-border bg-muted/50 px-1.75 py-0.5 font-mono text-[11px]">
          /
        </kbd>
      )}
    </label>
  );
}
