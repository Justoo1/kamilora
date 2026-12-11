"use client";

import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle, Plus } from "lucide-react";

import {
  bulkDeleteDeviations,
  getDeviations,
  DEVIATION_STATE_LABELS,
  DEVIATION_RECORD_TYPE_LABELS,
  DEVIATION_DISPOSITION_LABELS,
  DEVIATION_PAGER_SCOPE,
  type DeviationListItem,
  type DeviationRecordType,
} from "@/lib/qadm";
import { queryKeys } from "@/lib/query-keys";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { rememberRecordList } from "@/lib/record-pager";
import { useUrlFilters } from "@/lib/use-url-filters";

import { FilterSelect, PrimaryButton } from "@/components/erp";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { QADM_PAGE_SIZES, QadmRecordList, QadmSearch } from "./QadmRecordList";
import { StatusBadge } from "./StatusBadge";

const FILTER_DEFAULTS = {
  q: "",
  record_type: "",
  page: 1,
  size: QADM_PAGE_SIZES[0],
  sort: "",
  dir: "asc" as SortDir,
};

export function DeviationListContent() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { q, page, size } = filters;
  const recordType = (filters.record_type || undefined) as DeviationRecordType | undefined;
  const sort = sortParam(filters.sort, filters.dir);

  const query = { q: q.trim() || undefined, sort, record_type: recordType };
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: queryKeys.qadm.deviations.list({ page, size, q, sort, recordType }),
    queryFn: () => getDeviations({ ...query, page, size }),
    placeholderData: keepPreviousData,
  });

  const filtered = !!q || !!recordType;

  return (
    <QadmRecordList<DeviationListItem>
      title="Deviations / NCRs"
      crumbs={[{ label: "QADM", href: "/qadm" }]}
      noun="deviation"
      icon={<AlertTriangle />}
      emptyTitle={filtered ? "No deviations match these filters" : "No deviations found"}
      emptyHint={
        filtered
          ? "Try a different search or record type."
          : "Raise a deviation or non-conformance to begin investigating it."
      }
      sort={{ sort: filters.sort, dir: filters.dir }}
      onSort={(field) => setFilters({ ...nextSort(filters, field), page: 1 })}
      filters={
        <>
          <QadmSearch
            value={q}
            onChange={(value) => setFilters({ q: value, page: 1 })}
            placeholder="Search number or description…"
          />
          <FilterSelect
            aria-label="Record type"
            value={filters.record_type}
            onChange={(e) => setFilters({ record_type: e.target.value, page: 1 })}
          >
            <option value="">All record types</option>
            {Object.entries(DEVIATION_RECORD_TYPE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </FilterSelect>
        </>
      }
      columns={[
        {
          label: "Number",
          sortKey: "deviation_number",
          render: (d) => <span className="font-mono text-foreground">{d.deviation_number}</span>,
        },
        {
          label: "Type",
          sortKey: "record_type",
          render: (d) => (
            <span className="text-xs text-muted-foreground">
              {DEVIATION_RECORD_TYPE_LABELS[d.record_type]}
            </span>
          ),
        },
        {
          label: "State",
          sortKey: "state",
          render: (d) => (
            <StatusBadge status={d.state} label={DEVIATION_STATE_LABELS[d.state]} />
          ),
        },
        {
          label: "Disposition",
          sortKey: "disposition_outcome",
          render: (d) => (
            <span className="text-xs text-muted-foreground">
              {d.disposition_outcome ? DEVIATION_DISPOSITION_LABELS[d.disposition_outcome] : "—"}
            </span>
          ),
        },
      ]}
      rows={data?.items ?? []}
      loading={isLoading}
      error={error}
      rowHref={(d) => `/qadm/deviations/${d.id}`}
      rowLabel={(d) => d.deviation_number}
      // This page in its order plus the query, so the pager can load the next pages.
      onOpen={(d) =>
        rememberRecordList(
          DEVIATION_PAGER_SCOPE,
          {
            total: data?.total ?? 0,
            pageSize: size,
            pages: { [data?.page ?? page]: (data?.items ?? []).map((r) => r.id) },
            query,
          },
          d.id,
        )
      }
      isDeletable={(d) => d.state === "draft"}
      deleteAction="archive"
      bulkDelete={bulkDeleteDeviations}
      invalidateKey={queryKeys.qadm.deviations.all()}
      pager={{
        page,
        pages: data?.pages ?? 1,
        size,
        total: data?.total ?? 0,
        onPage: (p) => setFilters({ page: p }),
        onSize: (s) => setFilters({ size: s, page: 1 }),
        busy: isFetching,
      }}
      actions={
        <PermissionGate appId="qadm" action="deviation_report">
          <PrimaryButton onClick={() => router.push("/qadm/deviations/new")}>
            <Plus className="size-3.5" />
            New Deviation
          </PrimaryButton>
        </PermissionGate>
      }
    />
  );
}
