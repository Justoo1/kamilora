"use client";

import { useUrlFilters } from "@/lib/use-url-filters";

import { Tabs } from "./parts";
import { WorkAuditTab } from "./WorkAuditTab";
import { WorkBoardTab } from "./WorkBoardTab";
import { WorkTasksTab } from "./WorkTasksTab";

// General facility work (phase 6, from Alf Botchway's Facility Work): work with
// no reservation - cleaning, maintenance, checks - on a weekday rota. Board:
// who is on each day, fill gaps evenly, publish to calendars. Tasks: the rota.
// Audit: the append-only log of every change.

type Tab = "board" | "tasks" | "audit";
const TAB_DEFAULTS = { tab: "board" };

export function FacilityWorkContent() {
  const { filters, setFilters } = useUrlFilters(TAB_DEFAULTS);
  const tab: Tab = filters.tab === "tasks" || filters.tab === "audit" ? filters.tab : "board";
  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">Facility</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Facility Work</h1>
        </div>
        <Tabs<Tab>
          tabs={[
            { key: "board", label: "Board" },
            { key: "tasks", label: "Tasks" },
            { key: "audit", label: "Audit trail" },
          ]}
          value={tab}
          // Each tab keeps its own URL keys, so switching back finds it as it was.
          onChange={(t) => setFilters({ tab: t })}
        />
      </div>
      {/* Everything under the header scrolls; the header stays put. */}
      <div className="flex-1 min-h-0 overflow-auto flex flex-col">
        {tab === "board" ? <WorkBoardTab /> : tab === "tasks" ? <WorkTasksTab /> : <WorkAuditTab />}
      </div>
    </div>
  );
}
