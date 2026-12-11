"use client";

import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ClipboardList, Plus } from "lucide-react";

import {
  bulkDeleteAudits,
  getAudits,
  getAuditTypes,
  AUDIT_PRIORITY_LABELS,
  AUDIT_STATE_LABELS,
  AUDIT_PAGER_SCOPE,
  type AuditListItem,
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

const OPEN = (state: string) => state !== "completed" && state !== "cancelled";

export function AuditListContent() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { q, page, size } = filters;
  const sort = sortParam(filters.sort, filters.dir);

  const query = { q: q.trim() || undefined, sort };
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: queryKeys.qadm.audits.list({ page, size, q, sort }),
    queryFn: () => getAudits({ ...query, page, size }),
    placeholderData: keepPreviousData,
  });

  const { data: auditTypes = [] } = useQuery({
    queryKey: queryKeys.qadm.auditTypes.list(true),
    queryFn: () => getAuditTypes(true),
    staleTime: 5 * 60 * 1000,
  });
  const auditTypeName = (code: string) => auditTypes.find((t) => t.code === code)?.name ?? code;

  return (
    <QadmRecordList<AuditListItem>
      title="Audits"
      crumbs={[{ label: "QADM", href: "/qadm" }]}
      noun="audit"
      icon={<ClipboardList />}
      emptyTitle={q ? "No audits match your search" : "No audits found"}
      emptyHint={
        q
          ? "Try a different number, type or scope."
          : "Create your first audit to start a QA review or in-life facility audit."
      }
      sort={{ sort: filters.sort, dir: filters.dir }}
      onSort={(field) => setFilters({ ...nextSort(filters, field), page: 1 })}
      filters={
        <QadmSearch
          value={q}
          onChange={(value) => setFilters({ q: value, page: 1 })}
          placeholder="Search number, type or scope…"
        />
      }
      columns={[
        {
          label: "Audit #",
          sortKey: "audit_number",
          render: (a) => <span className="font-mono text-foreground">{a.audit_number}</span>,
        },
        {
          label: "Type",
          sortKey: "audit_type",
          render: (a) => (
            <span className="block max-w-[16rem] truncate" title={auditTypeName(a.audit_type)}>
              {auditTypeName(a.audit_type)}
            </span>
          ),
        },
        {
          label: "State",
          sortKey: "state",
          render: (a) => <StatusBadge status={a.state} label={AUDIT_STATE_LABELS[a.state]} />,
        },
        {
          label: "Priority",
          sortKey: "priority",
          render: (a) => (
            <span className="text-xs text-muted-foreground">{AUDIT_PRIORITY_LABELS[a.priority]}</span>
          ),
        },
        {
          label: "Scheduled",
          sortKey: "scheduled_date",
          render: (a) => (
            <span className="inline-flex items-center gap-2 text-xs text-muted-foreground">
              {a.scheduled_date ? formatDate(a.scheduled_date) : "—"}
              <OverdueBadge due={a.scheduled_date} open={OPEN(a.state)} />
            </span>
          ),
        },
      ]}
      rows={data?.items ?? []}
      loading={isLoading}
      error={error}
      rowHref={(a) => `/qadm/audits/${a.id}`}
      rowLabel={(a) => a.audit_number}
      // This page in its order plus the query, so the pager can load the next pages.
      onOpen={(a) =>
        rememberRecordList(
          AUDIT_PAGER_SCOPE,
          {
            total: data?.total ?? 0,
            pageSize: size,
            pages: { [data?.page ?? page]: (data?.items ?? []).map((r) => r.id) },
            query,
          },
          a.id,
        )
      }
      isDeletable={(a) => a.state === "draft"}
      deleteAction="delete_audit"
      bulkDelete={bulkDeleteAudits}
      invalidateKey={queryKeys.qadm.audits.all()}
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
        <PermissionGate appId="qadm" action="create_audit">
          <PrimaryButton onClick={() => router.push("/qadm/audits/new")}>
            <Plus className="size-3.5" />
            New Audit
          </PrimaryButton>
        </PermissionGate>
      }
    />
  );
}
