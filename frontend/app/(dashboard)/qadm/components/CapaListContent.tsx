"use client";

import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Plus, ShieldCheck } from "lucide-react";

import {
  bulkDeleteCapas,
  getCapas,
  CAPA_STATE_LABELS,
  CAPA_SOURCE_TYPE_LABELS,
  CAPA_PAGER_SCOPE,
  type CapaListItem,
} from "@/lib/qadm";
import { queryKeys } from "@/lib/query-keys";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { rememberRecordList } from "@/lib/record-pager";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useSettings } from "@/context/settings-context";

import { PrimaryButton } from "@/components/erp";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { QADM_PAGE_SIZES, QadmRecordList, QadmSearch } from "./QadmRecordList";
import { StatusBadge } from "./StatusBadge";

const FILTER_DEFAULTS = {
  q: "",
  page: 1,
  size: QADM_PAGE_SIZES[0],
  sort: "",
  dir: "asc" as SortDir,
};

export function CapaListContent() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { q, page, size } = filters;
  const sort = sortParam(filters.sort, filters.dir);

  const query = { q: q.trim() || undefined, sort };
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: queryKeys.qadm.capas.list({ page, size, q, sort }),
    queryFn: () => getCapas({ ...query, page, size }),
    placeholderData: keepPreviousData,
  });

  return (
    <QadmRecordList<CapaListItem>
      title="CAPA"
      crumbs={[{ label: "QADM", href: "/qadm" }]}
      noun="CAPA"
      icon={<ShieldCheck />}
      emptyTitle={q ? "No CAPAs match your search" : "No CAPAs found"}
      emptyHint={
        q
          ? "Try a different number or problem description."
          : "CAPAs are raised directly or converted from a finding/deviation disposition."
      }
      sort={{ sort: filters.sort, dir: filters.dir }}
      onSort={(field) => setFilters({ ...nextSort(filters, field), page: 1 })}
      filters={
        <QadmSearch
          value={q}
          onChange={(value) => setFilters({ q: value, page: 1 })}
          placeholder="Search number or problem…"
        />
      }
      columns={[
        {
          label: "CAPA #",
          sortKey: "capa_number",
          render: (c) => <span className="font-mono text-foreground">{c.capa_number}</span>,
        },
        {
          label: "Source",
          sortKey: "source_type",
          render: (c) => (
            <span className="text-xs text-muted-foreground">
              {CAPA_SOURCE_TYPE_LABELS[c.source_type]}
            </span>
          ),
        },
        {
          label: "State",
          sortKey: "state",
          render: (c) => <StatusBadge status={c.state} label={CAPA_STATE_LABELS[c.state]} />,
        },
        {
          label: "Due Date",
          sortKey: "due_date",
          render: (c) => (
            <span className="inline-flex items-center gap-2 text-xs text-muted-foreground">
              {c.due_date ? formatDate(c.due_date) : "—"}
              <OverdueBadge due={c.due_date} open={c.state !== "closed" && c.state !== "cancelled"} />
            </span>
          ),
        },
      ]}
      rows={data?.items ?? []}
      loading={isLoading}
      error={error}
      rowHref={(c) => `/qadm/capas/${c.id}`}
      rowLabel={(c) => c.capa_number}
      // This page in its order plus the query, so the pager can load the next pages.
      onOpen={(c) =>
        rememberRecordList(
          CAPA_PAGER_SCOPE,
          {
            total: data?.total ?? 0,
            pageSize: size,
            pages: { [data?.page ?? page]: (data?.items ?? []).map((r) => r.id) },
            query,
          },
          c.id,
        )
      }
      isDeletable={(c) => c.state === "draft"}
      deleteAction="archive"
      bulkDelete={bulkDeleteCapas}
      invalidateKey={queryKeys.qadm.capas.all()}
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
        <PermissionGate appId="qadm" action="capa_manage">
          <PrimaryButton onClick={() => router.push("/qadm/capas/new")}>
            <Plus className="size-3.5" />
            New CAPA
          </PrimaryButton>
        </PermissionGate>
      }
    />
  );
}
