"use client";

import { useEffect, useRef } from "react";
import { Search } from "lucide-react";
import { Input } from "@/components/ui/input";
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
    <div role="search" className="relative flex items-center">
      {/* Search icon */}
      <Search className="absolute left-3 size-4 text-muted-foreground pointer-events-none" />

      <Input
        ref={inputRef}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Search apps…"
        aria-label="Search applications"
        className={cn(
          "pl-9 pr-20 h-9 w-64 bg-muted/50 border-border focus-visible:ring-1",
          "focus-visible:ring-[#EF5323]/50 focus-visible:border-[#EF5323]/50",
          "placeholder:text-muted-foreground/60"
        )}
      />

      {/* Right adornment: result count or slash badge */}
      <div className="absolute right-3 flex items-center gap-1.5 pointer-events-none">
        {value ? (
          <span className="text-xs text-muted-foreground tabular-nums">
            {resultCount} app{resultCount !== 1 ? "s" : ""}
          </span>
        ) : (
          <kbd className="inline-flex items-center rounded border border-border bg-muted px-1.5 py-px text-[10px] font-mono text-muted-foreground">
            /
          </kbd>
        )}
      </div>
    </div>
  );
}
