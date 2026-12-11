"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CalendarClock, Check, Loader2 } from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import {
  fetchMyActivities,
  isActivitiesUnavailable,
  markActivityDone,
  type Activity,
  type ActivityState,
} from "@/lib/activities";
import { chatterRecordHref, resModelLabel } from "@/lib/synapse";
import { formatDate } from "@/lib/crm";
import { cn } from "@/lib/utils";

const GROUPS: { state: ActivityState; label: string; tone: string }[] = [
  { state: "overdue", label: "Overdue", tone: "text-destructive" },
  { state: "today", label: "Today", tone: "text-amber-600 dark:text-amber-400" },
  { state: "planned", label: "Planned", tone: "text-foreground" },
];

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

/**
 * My Activities — everything scheduled for the signed-in user across
 * opportunities, quotations and contacts (decision N7), grouped the way Odoo
 * grouped them: overdue, today, planned.
 *
 * Scheduled activities are a Chatter platform feature the chatter owner is
 * building (CRM tracker, "Dependencies handed off"). This page is written to
 * that contract (`lib/activities.ts`) and says so plainly until it lands.
 */
export function MyActivitiesContent() {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.activities.mine({ state: ["overdue", "today", "planned"] }),
    queryFn: () => fetchMyActivities({ state: ["overdue", "today", "planned"] }),
    retry: false,
  });

  const done = useMutation({
    mutationFn: (id: string) => markActivityDone(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["activities"] }),
  });

  const grouped = useMemo(() => {
    const out: Record<ActivityState, Activity[]> = { overdue: [], today: [], planned: [], done: [], cancelled: [] };
    for (const a of data ?? []) out[a.state]?.push(a);
    return out;
  }, [data]);

  const unavailable = error ? isActivitiesUnavailable(error) : false;

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">CRM · Sales</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">My Activities</h1>
        </div>
        {data && (
          <p className="text-xs text-muted-foreground">
            {grouped.overdue.length} overdue · {grouped.today.length} today · {grouped.planned.length} planned
          </p>
        )}
      </div>

      <div className="flex-1 overflow-auto px-5 py-4">
        {isLoading ? (
          <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="size-4 animate-spin" /> Loading…</p>
        ) : unavailable ? (
          <div className="mx-auto flex max-w-md flex-col items-center gap-2 py-20 text-center">
            <CalendarClock className="size-10 text-primary/20" />
            <p className="text-sm font-medium text-foreground">Activities are not switched on yet.</p>
            <p className="text-xs text-muted-foreground">
              Scheduled activities (calls, emails, meetings, to-dos with a due date) are being added to Chatter. Once they land, this page lists yours across opportunities, quotations and contacts, and each opportunity shows its next step.
            </p>
          </div>
        ) : error ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {messageFor(error)}
          </div>
        ) : (data ?? []).length === 0 ? (
          <div className="mx-auto flex max-w-md flex-col items-center gap-2 py-20 text-center">
            <CalendarClock className="size-10 text-primary/20" />
            <p className="text-sm font-medium text-foreground">Nothing scheduled.</p>
            <p className="text-xs text-muted-foreground">Activities you schedule on an opportunity, quotation or contact show up here when they are due.</p>
          </div>
        ) : (
          <div className="mx-auto flex max-w-4xl flex-col gap-5">
            {GROUPS.map(({ state, label, tone }) => {
              const rows = grouped[state];
              if (rows.length === 0) return null;
              return (
                <section key={state} className="rounded-xl border border-border bg-card">
                  <h2 className={cn("border-b border-border px-5 py-2.5 text-xs font-semibold uppercase tracking-wide", tone)}>
                    {label} · {rows.length}
                  </h2>
                  <ul>
                    {rows.map((a) => {
                      const href = chatterRecordHref(a.res_model, a.res_id);
                      return (
                        <li key={a.id} className="flex items-center gap-3 border-b border-border px-5 py-3 last:border-0">
                          <div className="min-w-0 flex-1">
                            <p className="text-sm text-foreground">
                              <span className="font-medium">{a.activity_type.name}</span>
                              {a.summary ? <span> — {a.summary}</span> : null}
                            </p>
                            <p className="text-xs text-muted-foreground">
                              {resModelLabel(a.res_model)}
                              {" · "}
                              {href ? (
                                <Link href={href} className="text-primary hover:underline">{a.res_title ?? "open record"}</Link>
                              ) : (
                                a.res_title ?? a.res_id
                              )}
                              {" · due "}
                              {formatDate(a.due_on)}
                            </p>
                          </div>
                          <button
                            type="button"
                            disabled={done.isPending}
                            onClick={() => done.mutate(a.id)}
                            className="flex h-7 items-center gap-1 rounded-md border border-border px-2.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-50"
                          >
                            <Check className="size-3.5" />
                            Done
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
