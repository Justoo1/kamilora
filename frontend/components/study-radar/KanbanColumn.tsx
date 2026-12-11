"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";
import { STATE_LABELS, STATE_STYLES, type StudyListItem, type StudyState } from "@/lib/study-radar";
import { KanbanCard } from "./KanbanCard";

export function KanbanColumn({
  state,
  studies,
  collapsed = false,
  onToggleCollapsed,
}: {
  state: StudyState;
  studies: StudyListItem[];
  /** Folded to a thin strip — not showing its cards. */
  collapsed?: boolean;
  onToggleCollapsed?: () => void;
}) {
  const style = STATE_STYLES[state];

  if (collapsed) {
    return (
      <div className="w-9 shrink-0 flex flex-col items-center rounded-xl py-2 transition-colors">
        <button
          onClick={onToggleCollapsed}
          title={`Expand ${STATE_LABELS[state]}`}
          className="flex items-center justify-center h-6 w-6 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted shrink-0"
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
        <span className={cn("h-2 w-2 rounded-full shrink-0 mt-2", style.dot)} />
        <span
          className="text-xs font-semibold text-foreground mt-3 whitespace-nowrap"
          style={{ writingMode: "vertical-rl", transform: "rotate(180deg)" }}
        >
          {STATE_LABELS[state]}
        </span>
        <span className="text-[10px] text-muted-foreground bg-muted rounded-full px-1 py-0.5 leading-none mt-3">
          {studies.length}
        </span>
      </div>
    );
  }

  return (
    <div className="w-72 shrink-0 flex flex-col rounded-xl p-2 transition-colors">
      <div className="flex items-center justify-between mb-3 px-1">
        <div className="flex items-center gap-2 min-w-0">
          <span className={cn("h-2 w-2 rounded-full shrink-0", style.dot)} />
          <span className="text-sm font-semibold text-foreground truncate">
            {STATE_LABELS[state]}
          </span>
          <span className="text-xs text-muted-foreground bg-muted rounded-full px-1.5 py-0.5 leading-none shrink-0">
            {studies.length}
          </span>
        </div>
        <button
          onClick={onToggleCollapsed}
          title={`Collapse ${STATE_LABELS[state]}`}
          className="flex items-center justify-center h-6 w-6 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted shrink-0"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="flex flex-col gap-2 flex-1 min-h-16">
        {studies.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border h-16 flex items-center justify-center">
            <span className="text-xs text-muted-foreground">No studies</span>
          </div>
        ) : (
          studies.map((study) => <KanbanCard key={study.id} study={study} />)
        )}
      </div>
    </div>
  );
}
