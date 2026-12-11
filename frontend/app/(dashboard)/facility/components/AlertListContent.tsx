"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Loader2, ShieldAlert } from "lucide-react";

import { useSettings } from "@/context/settings-context";

import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  ALERT_STATE_LABELS,
  ALERT_TYPE_LABELS,
  formatHours,
  getAlerts,
  updateAlertState,
  type AlertState,
} from "@/lib/facility";
import { sortRows } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

import {
  ClientPager,
  LIST_DEFAULTS,
  SearchBox,
  SortTh,
  TH_CLASS,
  pageSlice,
  useListFilters,
} from "./ListControls";

const PAGE_SIZE = 50;
const FILTER_DEFAULTS = { ...LIST_DEFAULTS, state: "" };

const STATE_TABS: { label: string; value: AlertState | "" }[] = [
  { label: "All", value: "" },
  { label: "New", value: "new" },
  { label: "Notified", value: "notified" },
  { label: "Acknowledged", value: "acknowledged" },
  { label: "Resolved", value: "resolved" },
];

const STATE_CLASSES: Record<AlertState, string> = {
  new: "bg-muted text-muted-foreground",
  notified: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  acknowledged: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  resolved: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
};



function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-32" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-28" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-28" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-16" /></td>
      <td className="px-4 py-3" />
    </tr>
  );
}

/** ERP-516 — a manager's Over-Scheduling Alerts inbox. The backend scopes the
 * list to the caller's own team unless they hold Facility Manager/Admin, so
 * this page needs no permission gate of its own — list_alerts() is the gate. */
export function AlertListContent() {
  const qc = useQueryClient();
  const { formatDate } = useSettings();
  const { filters, setFilters, search, setSearch, sortState, onSort } = useListFilters(FILTER_DEFAULTS);
  const stateFilter = filters.state as AlertState | "";
  const [actionError, setActionError] = useState<string | null>(null);
  const [pendingId, setPendingId] = useState<string | null>(null);

  const { data: alerts = [], isLoading: loading, error } = useQuery({
    queryKey: queryKeys.facility.alerts.list({ state: stateFilter || null, q: filters.q }),
    queryFn: () => getAlerts({ state: stateFilter || undefined, q: filters.q || undefined }),
  });

  const sorted = sortRows(alerts, sortState, {
    employee_name: (a) => a.employee_name,
    manager_name: (a) => a.manager_name,
    alert_type: (a) => ALERT_TYPE_LABELS[a.alert_type],
    scheduled_hours: (a) => Number(a.scheduled_hours),
    week_start_date: (a) => a.week_start_date,
    state: (a) => ALERT_STATE_LABELS[a.state],
  });
  const { rows, page } = pageSlice(sorted, filters.page, PAGE_SIZE);

  const { mutate: transition } = useMutation({
    mutationFn: ({ id, state }: { id: string; state: AlertState }) =>
      updateAlertState(id, state),
    onMutate: ({ id }) => {
      setActionError(null);
      setPendingId(id);
    },
    onSuccess: (updated) => {
      qc.invalidateQueries({ queryKey: queryKeys.facility.alerts.all() });
      toast(`Alert ${ALERT_STATE_LABELS[updated.state].toLowerCase()}`);
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.message : "Action failed.");
    },
    onSettled: () => setPendingId(null),
  });

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">
            Over-Scheduling Alerts
          </h1>
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
      <SearchBox value={search} onChange={setSearch} placeholder="Search employee or manager…" label="Search alerts" />
      <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 w-fit">
        {STATE_TABS.map((tab) => (
          <button
            key={tab.value}
            onClick={() => setFilters({ state: tab.value, page: 1 })}
            className={cn(
              "rounded-md px-3 py-1 text-xs font-medium transition-colors",
              stateFilter === tab.value
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {tab.label}
          </button>
        ))}
      </div>
      </div>

      <div className="flex-1 overflow-auto p-4">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertTriangle className="size-4 shrink-0" /> {error.message}
          </div>
        )}
        {actionError && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertTriangle className="size-4 shrink-0" /> {actionError}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <SortTh field="employee_name" state={sortState} onSort={onSort}>Employee</SortTh>
                  <SortTh field="manager_name" state={sortState} onSort={onSort}>Manager</SortTh>
                  <SortTh field="alert_type" state={sortState} onSort={onSort}>Type</SortTh>
                  <SortTh field="scheduled_hours" state={sortState} onSort={onSort} align="right">
                    Scheduled / Max (h)
                  </SortTh>
                  <SortTh field="week_start_date" state={sortState} onSort={onSort}>Week Of</SortTh>
                  <SortTh field="state" state={sortState} onSort={onSort}>State</SortTh>
                  <th className={cn(TH_CLASS, "text-right")}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading
                  ? Array.from({ length: 6 }).map((_, i) => <SkeletonRow key={i} />)
                  : rows.map((alert) => {
                      const isPending = pendingId === alert.id;
                      return (
                        <tr key={alert.id} className="border-b border-border last:border-0 hover:bg-muted/20">
                          <td className="px-4 py-3 font-medium text-foreground">{alert.employee_name}</td>
                          <td className="px-4 py-3 text-muted-foreground">{alert.manager_name ?? "—"}</td>
                          <td className="px-4 py-3 text-foreground">{ALERT_TYPE_LABELS[alert.alert_type]}</td>
                          <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">
                            {formatHours(alert.scheduled_hours)} / {formatHours(alert.max_hours)}
                          </td>
                          <td className="px-4 py-3 text-muted-foreground">
                            {formatDate(alert.week_start_date)}
                          </td>
                          <td className="px-4 py-3">
                            <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-medium", STATE_CLASSES[alert.state])}>
                              {ALERT_STATE_LABELS[alert.state]}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-right">
                            {alert.state === "notified" && (
                              <button
                                onClick={() => transition({ id: alert.id, state: "acknowledged" })}
                                disabled={isPending}
                                className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
                              >
                                {isPending ? <Loader2 className="size-3.5 animate-spin" /> : <ShieldAlert className="size-3.5" />}
                                Acknowledge
                              </button>
                            )}
                            {alert.state === "acknowledged" && (
                              <button
                                onClick={() => transition({ id: alert.id, state: "resolved" })}
                                disabled={isPending}
                                className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                              >
                                {isPending ? <Loader2 className="size-3.5 animate-spin" /> : <CheckCircle2 className="size-3.5" />}
                                Resolve
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
              </tbody>
            </table>
          </div>

          {!loading && alerts.length === 0 && (
            <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
              <ShieldAlert className="size-12 text-primary/20" />
              <p className="text-sm font-semibold text-foreground">
                {filters.q ? `No alerts match “${filters.q}”` : "No alerts"}
              </p>
              <p className="text-xs text-muted-foreground">
                Over-scheduling alerts appear here when an assignment pushes someone past
                their daily or weekly hour cap.
              </p>
            </div>
          )}
          {!loading && (
            <ClientPager
              page={page}
              pageSize={PAGE_SIZE}
              total={sorted.length}
              onPage={(next) => setFilters({ page: next })}
            />
          )}
        </div>
      </div>
    </div>
  );
}
