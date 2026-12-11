"use client";

import { cn } from "@/lib/utils";

export type CategoryTab = {
  id: string;
  name: string;
  count: number;
};

type CategoryTabsProps = {
  tabs: CategoryTab[];
  activeId: string;
  onChange: (id: string) => void;
};

export function CategoryTabs({ tabs, activeId, onChange }: CategoryTabsProps) {
  return (
    <nav
      aria-label="App categories"
      className="flex flex-wrap gap-1 border-b border-border pb-3 animate-launcher-fade"
      style={{ animationDelay: "150ms" }}
    >
      {tabs.map((tab) => {
        const active = tab.id === activeId;
        return (
          <button
            key={tab.id}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(tab.id)}
            className={cn(
              "flex h-9 cursor-pointer items-center gap-2 rounded-[10px] px-3.5 text-sm font-medium outline-none",
              "transition-all duration-250 focus-visible:ring-2 focus-visible:ring-primary/50",
              active
                ? "bg-primary text-primary-foreground"
                : "text-foreground/80 hover:bg-primary/8",
            )}
          >
            <span>{tab.name}</span>
            <span
              className={cn(
                "rounded-md px-1.5 py-px font-mono text-[11px] tabular-nums",
                active ? "bg-white/20 text-primary-foreground" : "bg-muted text-muted-foreground",
              )}
            >
              {tab.count}
            </span>
          </button>
        );
      })}
    </nav>
  );
}
