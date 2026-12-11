"use client";

import { useQuery } from "@tanstack/react-query";

import { AlertCircle, Bot, Coins, ShieldX, Wrench } from "lucide-react";

import {
  getUsageReport,
  providerLabel,
  type UsageProviderRow,
  type UsageUserRow,
} from "@/lib/ai-assistant";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { ariaSort, nextSort, sortRows, type SortDir, type SortState } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { SortHeader } from "@/components/shared/SortHeader";

import { cn } from "@/lib/utils";

function StatCard({
  icon: Icon,
  label,
  value,
  tone,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: number;
  tone?: "destructive";
}) {
  return (
    <div className="rounded-xl border border-border bg-card px-5 py-4 shadow-sm">
      <div className="flex items-center gap-2.5">
        <span
          className={cn(
            "flex size-7 items-center justify-center rounded-lg",
            tone === "destructive"
              ? "bg-destructive/10 text-destructive"
              : "bg-primary/10 text-primary",
          )}
        >
          <Icon className="size-4" />
        </span>
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
      </div>
      <p className="mt-3 font-mono text-2xl font-bold tabular-nums tracking-tight text-foreground">
        {value.toLocaleString()}
      </p>
    </div>
  );
}

function SkeletonRow({ cols }: { cols: number }) {
  return (
    <tr className="border-b border-border animate-pulse">
      {Array.from({ length: cols }).map((_, i) => (
        <td key={i} className="px-4 py-3">
          <div className="h-3 bg-muted rounded w-24" />
        </td>
      ))}
    </tr>
  );
}

const TH =
  "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";
const TH_NUM = `${TH} text-right`;
const TD_NUM = "px-4 py-3 text-right font-mono text-sm tabular-nums";

/** Date range and both tables' sort live in the URL (CB-16). The report comes
 *  back whole, so its tables sort client-side (`sortRows`). */
const FILTER_DEFAULTS = {
  date_from: "",
  date_to: "",
  sort: "",
  dir: "asc" as SortDir,
  psort: "",
  pdir: "asc" as SortDir,
};

const USER_SORT: Record<string, (row: UsageUserRow) => string | number | null> = {
  user: (row) => row.name ?? row.email,
  turns: (row) => row.turns,
  input_tokens: (row) => row.input_tokens,
  output_tokens: (row) => row.output_tokens,
  tool_calls: (row) => row.tool_calls,
  denied_tool_calls: (row) => row.denied_tool_calls,
};

const PROVIDER_SORT: Record<string, (row: UsageProviderRow) => string | number> = {
  provider: (row) => providerLabel(row.provider),
  turns: (row) => row.turns,
  input_tokens: (row) => row.input_tokens,
  output_tokens: (row) => row.output_tokens,
};

function SortTh({
  field,
  state,
  onSort,
  numeric,
  children,
}: {
  field: string;
  state: SortState;
  onSort: (field: string) => void;
  numeric?: boolean;
  children: React.ReactNode;
}) {
  return (
    <th className={numeric ? TH_NUM : TH} aria-sort={ariaSort(field, state)}>
      <SortHeader field={field} state={state} onSort={onSort} align={numeric ? "right" : "left"}>
        {children}
      </SortHeader>
    </th>
  );
}

export function UsageContent() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const dateFrom = filters.date_from;
  const dateTo = filters.date_to;
  // CB-01: an inverted range is refused here (and by the API) with a message
  // under "To", rather than silently returning an empty report.
  const rangeError =
    dateFrom && dateTo && dateTo < dateFrom ? "To date must be on or after From date." : null;

  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.aiAssistant.usage({
      date_from: dateFrom || null,
      date_to: dateTo || null,
    }),
    queryFn: () =>
      getUsageReport({
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
      }),
    enabled: !rangeError,
  });

  const dateToError = rangeError ?? fieldErrorsFrom(error).date_to ?? null;
  const bannerError = error ? formErrorFrom(error, "Couldn't load usage.") : null;

  const userSort: SortState = { sort: filters.sort, dir: filters.dir };
  const providerSort: SortState = { sort: filters.psort, dir: filters.pdir };
  const onUserSort = (field: string) => setFilters(nextSort(userSort, field));
  const onProviderSort = (field: string) => {
    const next = nextSort(providerSort, field);
    setFilters({ psort: next.sort, pdir: next.dir });
  };
  const users = sortRows(data?.users ?? [], userSort, USER_SORT);
  const providerRows = sortRows(data?.providers ?? [], providerSort, PROVIDER_SORT);

  return (
    <PermissionGate
      appId="ai_assistant"
      action="manage_config"
      fallback={
        <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
          <ShieldX className="size-12 text-primary/20" />
          <p className="text-sm font-semibold text-foreground">Admins only</p>
          <p className="text-xs text-muted-foreground">
            Assistant usage requires the AI Assistant Admin role.
          </p>
        </div>
      }
    >
      <div className="flex flex-col h-full">
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
          <div>
            <p className="text-[11px] text-muted-foreground">AI Assistant</p>
            <h1 className="text-base font-semibold text-foreground leading-tight">
              Usage
            </h1>
          </div>
          <div className="flex flex-col items-end gap-1">
            <div className="flex items-center gap-2 shrink-0">
              <input
                type="date"
                value={dateFrom}
                onChange={(e) => setFilters({ date_from: e.target.value })}
                max={dateTo || undefined}
                aria-label="From date"
                title="From date"
                className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
              />
              <span className="text-xs text-muted-foreground">–</span>
              <input
                type="date"
                value={dateTo}
                onChange={(e) => setFilters({ date_to: e.target.value })}
                min={dateFrom || undefined}
                aria-label="To date"
                title="To date"
                aria-invalid={dateToError ? true : undefined}
                className={cn(
                  "h-8 rounded-lg border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary",
                  dateToError ? "border-destructive" : "border-border",
                )}
              />
            </div>
            {dateToError && (
              <p role="alert" className="text-[11px] text-destructive">
                {dateToError}
              </p>
            )}
          </div>
        </div>

        <div className="flex-1 overflow-auto px-4 py-4 flex flex-col gap-4">
          {bannerError && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {bannerError}
            </div>
          )}

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <StatCard icon={Bot} label="Assistant turns" value={data?.totals.turns ?? 0} />
            <StatCard
              icon={Coins}
              label="Tokens (in + out)"
              value={
                (data?.totals.input_tokens ?? 0) + (data?.totals.output_tokens ?? 0)
              }
            />
            <StatCard icon={Wrench} label="Tool calls" value={data?.totals.tool_calls ?? 0} />
            <StatCard
              icon={ShieldX}
              label="Denied tool calls"
              value={data?.totals.denied_tool_calls ?? 0}
              tone="destructive"
            />
          </div>

          {/* Per user */}
          <div className="rounded-xl border border-border bg-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    <SortTh field="user" state={userSort} onSort={onUserSort}>
                      User
                    </SortTh>
                    <SortTh field="turns" state={userSort} onSort={onUserSort} numeric>
                      Turns
                    </SortTh>
                    <SortTh field="input_tokens" state={userSort} onSort={onUserSort} numeric>
                      Tokens in
                    </SortTh>
                    <SortTh field="output_tokens" state={userSort} onSort={onUserSort} numeric>
                      Tokens out
                    </SortTh>
                    <SortTh field="tool_calls" state={userSort} onSort={onUserSort} numeric>
                      Tool calls
                    </SortTh>
                    <SortTh
                      field="denied_tool_calls"
                      state={userSort}
                      onSort={onUserSort}
                      numeric
                    >
                      Denied
                    </SortTh>
                  </tr>
                </thead>
                <tbody>
                  {loading ? (
                    Array.from({ length: 5 }).map((_, i) => (
                      <SkeletonRow key={i} cols={6} />
                    ))
                  ) : users.length === 0 ? (
                    <tr>
                      <td
                        colSpan={6}
                        className="px-4 py-10 text-center text-xs text-muted-foreground"
                      >
                        No assistant activity in this period.
                      </td>
                    </tr>
                  ) : (
                    users.map((row) => (
                      <tr
                        key={row.user_id}
                        className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors"
                      >
                        <td className="max-w-xs px-4 py-3">
                          <span className="block truncate" title={row.email ?? undefined}>
                            <span className="text-foreground">
                              {row.name ?? row.email ?? "Former user"}
                            </span>
                            {row.name && row.email && (
                              <span className="ml-2 text-xs text-muted-foreground">
                                {row.email}
                              </span>
                            )}
                          </span>
                        </td>
                        <td className={TD_NUM}>{row.turns.toLocaleString()}</td>
                        <td className={TD_NUM}>{row.input_tokens.toLocaleString()}</td>
                        <td className={TD_NUM}>{row.output_tokens.toLocaleString()}</td>
                        <td className={TD_NUM}>{row.tool_calls.toLocaleString()}</td>
                        <td
                          className={cn(
                            TD_NUM,
                            row.denied_tool_calls > 0 && "text-destructive",
                          )}
                        >
                          {row.denied_tool_calls.toLocaleString()}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
            {(data?.users_omitted ?? 0) > 0 && (
              <p className="px-4 py-2 text-xs text-muted-foreground border-t border-border">
                {data?.users_omitted} more user{(data?.users_omitted ?? 0) > 1 && "s"} not
                shown — narrow the date range.
              </p>
            )}
          </div>

          {/* Per provider */}
          <div className="rounded-xl border border-border bg-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    <SortTh field="provider" state={providerSort} onSort={onProviderSort}>
                      Provider
                    </SortTh>
                    <SortTh field="turns" state={providerSort} onSort={onProviderSort} numeric>
                      Turns
                    </SortTh>
                    <SortTh
                      field="input_tokens"
                      state={providerSort}
                      onSort={onProviderSort}
                      numeric
                    >
                      Tokens in
                    </SortTh>
                    <SortTh
                      field="output_tokens"
                      state={providerSort}
                      onSort={onProviderSort}
                      numeric
                    >
                      Tokens out
                    </SortTh>
                  </tr>
                </thead>
                <tbody>
                  {loading ? (
                    <SkeletonRow cols={4} />
                  ) : providerRows.length === 0 ? (
                    <tr>
                      <td
                        colSpan={4}
                        className="px-4 py-10 text-center text-xs text-muted-foreground"
                      >
                        No provider activity in this period.
                      </td>
                    </tr>
                  ) : (
                    providerRows.map((row) => (
                      <tr
                        key={row.provider}
                        className="border-b border-border last:border-0"
                      >
                        <td className="px-4 py-3 text-foreground">{providerLabel(row.provider)}</td>
                        <td className={TD_NUM}>{row.turns.toLocaleString()}</td>
                        <td className={TD_NUM}>{row.input_tokens.toLocaleString()}</td>
                        <td className={TD_NUM}>{row.output_tokens.toLocaleString()}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </PermissionGate>
  );
}
