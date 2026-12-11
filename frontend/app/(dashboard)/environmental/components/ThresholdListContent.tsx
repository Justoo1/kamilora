"use client";

/**
 * Alarm limits.
 *
 * Gated on `manage_thresholds`, not `configure`. The legacy Odoo ACL granted
 * every internal user full CRUD on this table, so anyone with a login could
 * silence environmental monitoring for the whole facility.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordList } from "@/lib/record-pager";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  ALARM_SEVERITY_LABELS,
  METRIC_LABELS,
  METRIC_UNITS,
  THRESHOLD_PAGER_SCOPE,
  bulkDeleteThresholds,
  fetchThresholds,
  thresholdTarget,
  type Metric,
  type Threshold,
  type ThresholdScope,
} from "@/lib/environmental";

const FILTER_DEFAULTS = {
  q: "",
  metric: "" as Metric | "",
  scope: "" as ThresholdScope | "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

function band(t: Threshold): string {
  const unit = METRIC_UNITS[t.metric];
  if (t.min_value !== null && t.max_value !== null) {
    return `${t.min_value} – ${t.max_value} ${unit}`;
  }
  if (t.max_value !== null) return `≤ ${t.max_value} ${unit}`;
  return `≥ ${t.min_value} ${unit}`;
}

function ThresholdListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);

  const params = {
    q: filters.q.trim() || undefined,
    metric: filters.metric || undefined,
    scope: filters.scope || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching } = useQuery({
    queryKey: queryKeys.environmental.thresholds.list(params),
    queryFn: () => fetchThresholds(params),
  });

  const rows = data?.items ?? [];

  // Saves this page and the list's query, so the threshold page's ‹ › step
  // through the list in this order, loading further pages as needed.
  const openThreshold = (thresholdId: string) => {
    const { page, size, ...query } = params;
    rememberRecordList(
      THRESHOLD_PAGER_SCOPE,
      { total: data?.total ?? rows.length, pageSize: size, pages: { [data?.page ?? page]: rows.map((t) => t.id) }, query },
      thresholdId,
    );
  };

  const allOnPageSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };

  const onSort = (field: string) =>
    changeFilters({ ...nextSort(sortState, field), page: 1 });

  const deleteMutation = useMutation({
    mutationFn: () => bulkDeleteThresholds([...selected]),
    onSuccess: () => {
      setSelected(new Set());
      setConfirmOpen(false);
      queryClient.invalidateQueries({
        queryKey: queryKeys.environmental.thresholds.all(),
      });
    },
  });

  return (
    <>
      <ListPage
        title="Thresholds"
        crumbs={[
          { label: "Environmental", href: "/environmental" },
          { label: "Configuration" },
        ]}
        actions={
          <div className="flex items-center gap-2">
            {selected.size > 0 && (
              <GhostButton onClick={() => setConfirmOpen(true)}>
                Delete ({selected.size})
              </GhostButton>
            )}
            <Link href="/environmental/configuration/thresholds/new">
              <PrimaryButton>New Threshold</PrimaryButton>
            </Link>
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search name, room, logger…"
              aria-label="Search thresholds"
              maxLength={200}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <FilterSelect
              value={filters.metric}
              onChange={(e) =>
                changeFilters({ metric: e.target.value as Metric, page: 1 })
              }
              aria-label="Metric"
            >
              <option value="">All metrics</option>
              {(Object.keys(METRIC_LABELS) as Metric[]).map((m) => (
                <option key={m} value={m}>
                  {METRIC_LABELS[m]}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect
              value={filters.scope}
              onChange={(e) =>
                changeFilters({ scope: e.target.value as ThresholdScope, page: 1 })
              }
              aria-label="Scope"
            >
              <option value="">All scopes</option>
              <option value="company">Company-wide</option>
              <option value="room">Per room</option>
              <option value="device">Per logger</option>
            </FilterSelect>
          </>
        }
        footer={
          data ? (
            <Pager
              page={data.page}
              pages={data.pages}
              size={data.size}
              total={data.total}
              onPage={(page) => changeFilters({ page })}
              busy={isFetching}
              noun="thresholds"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        <div className="border-b border-border bg-muted/20 px-6 py-3">
          <p className="text-xs text-muted-foreground">
            The most specific active threshold wins: a logger&apos;s own limit
            overrides its room&apos;s, which overrides the company default. A metric
            with no threshold is simply not monitored.
          </p>
        </div>

        <ListTable
          minWidth="min-w-[1000px]"
          head={
            <>
              <Th className="w-10">
                <input
                  type="checkbox"
                  checked={allOnPageSelected}
                  onChange={() =>
                    setSelected((prev) => {
                      const next = new Set(prev);
                      if (allOnPageSelected) rows.forEach((r) => next.delete(r.id));
                      else rows.forEach((r) => next.add(r.id));
                      return next;
                    })
                  }
                  aria-label="Select all on this page"
                  className="size-3.5 cursor-pointer"
                />
              </Th>
              <SortableTh field="name" state={sortState} onSort={onSort}>
                Name
              </SortableTh>
              <SortableTh field="metric" state={sortState} onSort={onSort}>
                Metric
              </SortableTh>
              <SortableTh field="scope" state={sortState} onSort={onSort}>
                Applies to
              </SortableTh>
              <SortableTh field="band" state={sortState} onSort={onSort} align="right">
                Band
              </SortableTh>
              <SortableTh
                field="min_duration_minutes"
                state={sortState}
                onSort={onSort}
                align="right"
              >
                Debounce
              </SortableTh>
              <SortableTh
                field="hysteresis"
                state={sortState}
                onSort={onSort}
                align="right"
              >
                Hysteresis
              </SortableTh>
              <SortableTh field="severity" state={sortState} onSort={onSort}>
                Severity
              </SortableTh>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>
                Active
              </SortableTh>
            </>
          }
        >
          {rows.map((t) => (
            <Tr key={t.id} highlight={selected.has(t.id)}>
              <Td>
                <input
                  type="checkbox"
                  checked={selected.has(t.id)}
                  onChange={() =>
                    setSelected((prev) => {
                      const next = new Set(prev);
                      if (next.has(t.id)) next.delete(t.id);
                      else next.add(t.id);
                      return next;
                    })
                  }
                  aria-label={`Select ${t.name}`}
                  className="size-3.5 cursor-pointer"
                />
              </Td>
              <Td className="max-w-[18rem] truncate" title={t.name}>
                <Link
                  href={`/environmental/configuration/thresholds/${t.id}`}
                  onClick={() => openThreshold(t.id)}
                  className="text-primary underline-offset-2 hover:underline"
                >
                  {t.name}
                </Link>
              </Td>
              <Td>{METRIC_LABELS[t.metric]}</Td>
              <Td className="max-w-[14rem] truncate" title={thresholdTarget(t)}>
                {thresholdTarget(t)}
              </Td>
              <Td align="right" className="font-mono tabular-nums">
                {band(t)}
              </Td>
              <Td
                align="right"
                className="tabular-nums"
                title="A breach must persist this long before an alarm opens"
              >
                {t.min_duration_minutes} min
              </Td>
              <Td
                align="right"
                className="tabular-nums"
                title="How far back inside the band a reading must come before the alarm closes"
              >
                {t.hysteresis} {METRIC_UNITS[t.metric]}
              </Td>
              <Td>
                <StatusPill tone={t.severity === "critical" ? "warn" : "info"}>
                  {ALARM_SEVERITY_LABELS[t.severity]}
                </StatusPill>
              </Td>
              <Td>
                {t.is_active ? (
                  <StatusPill tone="good">Active</StatusPill>
                ) : (
                  <StatusPill tone="neutral">Inactive</StatusPill>
                )}
              </Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={9} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading thresholds…"
                    : filters.q || filters.metric || filters.scope
                      ? "No thresholds match these filters."
                      : "No thresholds configured. Metrics without one are not monitored."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} threshold${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            Any metric left without a threshold stops being monitored — no alarm
            will be raised for it, however far out of range it goes.
            <br />
            <br />
            A threshold that has raised alarms can&apos;t be deleted. To stop
            alarming while keeping the limits on record, edit the threshold and
            clear <strong>Active</strong> instead.
          </>
        }
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        // The ApiError itself: ConfirmDialog prints its message, which for a
        // 409 names the thresholds in use and what to do instead.
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => {
          deleteMutation.reset();
          setConfirmOpen(false);
        }}
      />
    </>
  );
}

export function ThresholdListContent() {
  return (
    <PermissionGate
      appId="environmental"
      action="manage_thresholds"
      fallback={<AccessDenied />}
    >
      <ThresholdListInner />
    </PermissionGate>
  );
}
