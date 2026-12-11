"use client";

/**
 * The cross-study timeline.
 *
 * Fed by the milestone calendar endpoint rather than by fetching each study's
 * milestones in turn — the same rows serve the calendar and the Gantt; they
 * differ in how they are drawn, not in what they are.
 *
 * A window is required rather than defaulted to "everything". A CRO with three
 * years of history would otherwise render a chart nobody can read, from a query
 * nobody wants to run.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { CalendarRange } from "lucide-react";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { StudyGantt } from "@/components/study-radar/StudyGantt";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchActivities,
  fetchMilestoneCalendar,
  fetchStudies,
  type CalendarEntry,
  type Milestone,
} from "@/lib/study-radar";

function isoDate(date: Date): string {
  return date.toISOString().slice(0, 10);
}

function defaultWindow(): { from: string; to: string } {
  const now = new Date();
  const from = new Date(now);
  from.setMonth(from.getMonth() - 1);
  const to = new Date(now);
  to.setMonth(to.getMonth() + 3);
  return { from: isoDate(from), to: isoDate(to) };
}

/**
 * The calendar feed carries everything the Gantt needs except the fields it
 * never reads, so the rows are widened rather than re-fetched.
 */
function asMilestone(entry: CalendarEntry): Milestone {
  return {
    ...entry,
    related_milestone_id: null,
    is_enforce_related_timeline: true,
    bill_milestone: false,
    notes: null,
    version: 1,
    open_change_request: null,
  };
}

export default function StudiesGanttPage() {
  const initial = useMemo(() => defaultWindow(), []);
  const [from, setFrom] = useState(initial.from);
  const [to, setTo] = useState(initial.to);
  const [studyId, setStudyId] = useState("");

  const params = { date_from: from, date_to: to, study_id: studyId || undefined };

  const { data: entries = [], isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.milestoneCalendar(params),
    queryFn: () => fetchMilestoneCalendar(params),
  });
  const { data: studies = [] } = useQuery({
    queryKey: queryKeys.studyRadar.studies.list({ forGantt: true }),
    queryFn: () => fetchStudies({}),
  });
  const { data: activities = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.activities({ include_inactive: true }),
    queryFn: () => fetchActivities({ include_inactive: true }),
  });

  const labels = useMemo(() => {
    const activityNames = new Map(activities.map((a) => [a.id, a.name]));
    const studyLabels = new Map(
      studies.map((s) => [s.id, s.study_number ?? s.title]),
    );
    return (milestone: Milestone) => {
      const activity = activityNames.get(milestone.activity_id) ?? "Activity";
      // Across studies the activity name alone is ambiguous — six studies all
      // have a "Dosing" row.
      const study = studyLabels.get(milestone.study_id);
      return study ? `${study} · ${activity}` : activity;
    };
  }, [activities, studies]);

  const milestones = useMemo(() => entries.map(asMilestone), [entries]);

  return (
    <PermissionGate
      appId="study_radar"
      action="read"
      fallback={
        <div className="p-8 text-center text-sm text-muted-foreground">
          Projects is restricted.
        </div>
      }
    >
      <div className="flex flex-1 flex-col gap-4 p-6">
        <div>
          <h1 className="text-lg font-semibold text-foreground">Study Gantt</h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            Planned and actual windows across studies, with dependencies drawn
            where they exist.
          </p>
        </div>

        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1.5">
            <label
              htmlFor="sr-gantt-from"
              className="text-xs font-medium text-muted-foreground"
            >
              From
            </label>
            <Input
              id="sr-gantt-from"
              type="date"
              value={from}
              onChange={(e) => setFrom(e.target.value)}
              className="h-9"
            />
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor="sr-gantt-to"
              className="text-xs font-medium text-muted-foreground"
            >
              To
            </label>
            <Input
              id="sr-gantt-to"
              type="date"
              value={to}
              onChange={(e) => setTo(e.target.value)}
              className="h-9"
            />
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor="sr-gantt-study"
              className="text-xs font-medium text-muted-foreground"
            >
              Study
            </label>
            <select
              id="sr-gantt-study"
              value={studyId}
              onChange={(e) => setStudyId(e.target.value)}
              className="h-9 rounded-md border border-border bg-background px-2 text-sm"
            >
              <option value="">All studies</option>
              {studies.map((study) => (
                <option key={study.id} value={study.id}>
                  {study.study_number ?? "Unnumbered"} — {study.title}
                </option>
              ))}
            </select>
          </div>
          {studyId && (
            <Button asChild size="sm" variant="ghost">
              <Link href={`/study-radar/studies/${studyId}`}>Open study</Link>
            </Button>
          )}
        </div>

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Loading the timeline…</p>
        ) : milestones.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-1 py-20 text-center">
            <CalendarRange className="mb-1 h-6 w-6 text-muted-foreground" />
            <p className="text-sm text-foreground">Nothing in this window</p>
            <p className="text-xs text-muted-foreground">
              Widen the dates, or pick a different study.
            </p>
          </div>
        ) : (
          <StudyGantt milestones={milestones} labelFor={labels} />
        )}
      </div>
    </PermissionGate>
  );
}
