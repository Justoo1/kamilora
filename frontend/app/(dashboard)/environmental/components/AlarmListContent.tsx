"use client";

/**
 * Excursion log.
 *
 * One row per excursion, not per breaching reading. A six-hour excursion at
 * 5-minute sampling is 72 readings and exactly one row here — the legacy posted
 * a separate notification for every one of them.
 *
 * **Deliberately has pagination but NO bulk delete**, which departs from the
 * list-page rule in the root CLAUDE.md. Recorded here rather than left to be
 * rediscovered, because the rule otherwise reads as an oversight:
 *
 * An alarm is the record that a room holding animals went out of its
 * acceptable band. It is the evidence a GLP inspection asks for, and the one
 * thing in this module nobody should be able to erase — so there is no
 * `/alarms/bulk-delete` route to call, by design, and no `delete` verb that
 * would reach one. Alarms leave the default view by being *resolved*, and a
 * resolved alarm is still there behind the filter.
 *
 * The two list pages that do delete in bulk — Devices and Thresholds — destroy
 * configuration, not evidence.
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  FilterCheck,
  FilterInput,
  FilterSelect,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordList } from "@/lib/record-pager";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  ALARM_SEVERITY_LABELS,
  ALARM_PAGER_SCOPE,
  ALARM_STATE_LABELS,
  CHART_METRICS,
  METRIC_LABELS,
  fetchAlarms,
  type AlarmEvent,
  type AlarmSeverity,
  type AlarmState,
  type Metric,
} from "@/lib/environmental";

const FILTER_DEFAULTS = {
  q: "",
  state: "" as AlarmState | "",
  severity: "" as AlarmSeverity | "",
  metric: "" as Metric | "",
  open_only: false,
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

function describe(alarm: AlarmEvent): string {
  if (alarm.kind === "device_offline") return "Logger stopped reporting";
  const direction = alarm.kind === "above_max" ? "above" : "below";
  const limit = alarm.kind === "above_max" ? alarm.threshold_max : alarm.threshold_min;
  return limit === null
    ? `${METRIC_LABELS[alarm.metric]} ${direction} limit`
    : `${METRIC_LABELS[alarm.metric]} ${direction} ${limit} ${alarm.unit ?? ""}`.trim();
}

function duration(alarm: AlarmEvent): string {
  const end = alarm.resolved_at ? new Date(alarm.resolved_at) : new Date();
  const hours = (end.getTime() - new Date(alarm.opened_at).getTime()) / 3_600_000;
  if (hours < 1) return `${Math.round(hours * 60)}m`;
  if (hours < 48) return `${hours.toFixed(1)}h`;
  return `${(hours / 24).toFixed(1)}d`;
}

function AlarmListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDateTime } = useSettings();
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) =>
    setFilters({ ...nextSort(sortState, field), page: 1 });

  const params = {
    q: filters.q.trim() || undefined,
    sort: sortParam(filters.sort, filters.dir),
    state: filters.state || undefined,
    severity: filters.severity || undefined,
    metric: filters.metric || undefined,
    open_only: filters.open_only || undefined,
    page: filters.page,
    size: PAGE_SIZE,
  };

  const { data, isFetching } = useQuery({
    queryKey: queryKeys.environmental.alarms.list(params),
    queryFn: () => fetchAlarms(params),
  });

  const rows = data?.items ?? [];

  // Saves this page and the log's query, so the alarm page's ‹ › step through
  // the log in this order, loading further pages as needed.
  const openAlarm = (alarmId: string) => {
    const { page, size, ...query } = params;
    rememberRecordList(
      ALARM_PAGER_SCOPE,
      { total: data?.total ?? rows.length, pageSize: size, pages: { [data?.page ?? page]: rows.map((a) => a.id) }, query },
      alarmId,
    );
  };

  return (
    <ListPage
      title="Alarms"
      crumbs={[{ label: "Environmental", href: "/environmental" }]}
      filters={
        <>
          <FilterInput
            type="search"
            placeholder="Search room or logger…"
            aria-label="Search alarms"
            maxLength={200}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
          />
          <FilterSelect
            value={filters.state}
            onChange={(e) =>
              setFilters({ state: e.target.value as AlarmState, page: 1 })
            }
            aria-label="State"
          >
            <option value="">All states</option>
            {(Object.keys(ALARM_STATE_LABELS) as AlarmState[]).map((st) => (
              <option key={st} value={st}>
                {ALARM_STATE_LABELS[st]}
              </option>
            ))}
          </FilterSelect>
          <FilterSelect
            value={filters.severity}
            onChange={(e) =>
              setFilters({ severity: e.target.value as AlarmSeverity, page: 1 })
            }
            aria-label="Severity"
          >
            <option value="">All severities</option>
            {(["critical", "warning", "info"] as AlarmSeverity[]).map((sev) => (
              <option key={sev} value={sev}>
                {ALARM_SEVERITY_LABELS[sev]}
              </option>
            ))}
          </FilterSelect>
          <FilterSelect
            value={filters.metric}
            onChange={(e) => setFilters({ metric: e.target.value as Metric, page: 1 })}
            aria-label="Metric"
          >
            <option value="">All metrics</option>
            {CHART_METRICS.map((m) => (
              <option key={m} value={m}>
                {METRIC_LABELS[m]}
              </option>
            ))}
          </FilterSelect>
          <FilterCheck
            label="Unresolved only"
            checked={filters.open_only}
            onChange={(v) => setFilters({ open_only: v, page: 1 })}
          />
        </>
      }
      footer={
        data ? (
          <Pager
            page={data.page}
            pages={data.pages}
            size={data.size}
            total={data.total}
            onPage={(page) => setFilters({ page })}
            busy={isFetching}
            noun="alarms"
          />
        ) : undefined
      }
      scrollKey={filters.page}
    >
      <ListTable
        minWidth="min-w-[1000px]"
        head={
          <>
            <SortableTh field="opened_at" state={sortState} onSort={onSort}>
              Opened
            </SortableTh>
            <SortableTh field="room" state={sortState} onSort={onSort}>
              Room
            </SortableTh>
            <SortableTh field="metric" state={sortState} onSort={onSort}>
              What happened
            </SortableTh>
            <SortableTh field="severity" state={sortState} onSort={onSort}>
              Severity
            </SortableTh>
            <SortableTh field="state" state={sortState} onSort={onSort}>
              State
            </SortableTh>
            <SortableTh field="peak_value" state={sortState} onSort={onSort} align="right">
              Worst
            </SortableTh>
            <Th align="right">Duration</Th>
            <SortableTh
              field="notification_count"
              state={sortState}
              onSort={onSort}
              align="right"
            >
              Notified
            </SortableTh>
          </>
        }
      >
        {rows.map((alarm) => (
          <Tr key={alarm.id}>
            <Td>
              <Link
                href={`/environmental/alarms/${alarm.id}`}
                onClick={() => openAlarm(alarm.id)}
                className="text-primary underline-offset-2 hover:underline"
              >
                {formatDateTime(alarm.opened_at)}
              </Link>
            </Td>
            <Td
              className="max-w-[14rem] truncate"
              title={alarm.room_name ?? alarm.device_serial ?? undefined}
            >
              {alarm.room_name ?? alarm.device_serial ?? (
                <span className="text-muted-foreground">Unassigned</span>
              )}
            </Td>
            <Td className="max-w-[18rem] truncate" title={describe(alarm)}>
              {describe(alarm)}
            </Td>
            <Td>
              <StatusPill
                tone={
                  alarm.severity === "critical"
                    ? "warn"
                    : alarm.severity === "warning"
                      ? "warn"
                      : "info"
                }
              >
                {ALARM_SEVERITY_LABELS[alarm.severity]}
              </StatusPill>
            </Td>
            <Td>
              <StatusPill
                tone={
                  alarm.state === "resolved"
                    ? "good"
                    : alarm.state === "acknowledged"
                      ? "info"
                      : "warn"
                }
              >
                {ALARM_STATE_LABELS[alarm.state]}
              </StatusPill>
            </Td>
            <Td align="right" className="font-mono tabular-nums">
              {alarm.kind === "device_offline" ? (
                <span className="text-muted-foreground">n/a</span>
              ) : (
                `${alarm.peak_value.toFixed(2)} ${alarm.unit ?? ""}`.trim()
              )}
            </Td>
            <Td align="right" className="tabular-nums">
              {duration(alarm)}
            </Td>
            <Td align="right" className="tabular-nums text-muted-foreground">
              {/* How many times we actually told somebody — the legacy could
                  not answer this at all. */}
              {alarm.notification_count}
            </Td>
          </Tr>
        ))}
        {rows.length === 0 && (
          <Tr>
            <Td colSpan={8} align="center">
              <span className="text-muted-foreground">
                {data === undefined
                  ? "Loading alarms…"
                  : filters.q ||
                      filters.state ||
                      filters.severity ||
                      filters.metric ||
                      filters.open_only
                    ? "No alarms match these filters."
                    : "No alarms have been raised."}
              </span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </ListPage>
  );
}

export function AlarmListContent() {
  return (
    <PermissionGate appId="environmental" action="read" fallback={<AccessDenied />}>
      <AlarmListInner />
    </PermissionGate>
  );
}
