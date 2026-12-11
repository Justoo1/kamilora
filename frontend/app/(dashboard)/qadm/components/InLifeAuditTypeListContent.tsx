"use client";

import { ClipboardList } from "lucide-react";

import {
  bulkDeleteInLifeAuditTypes,
  getInLifeAuditTypes,
  IN_LIFE_AUDIT_TYPE_PAGER_SCOPE,
  type InLifeAuditTypeResponse,
} from "@/lib/qadm";
import { queryKeys } from "@/lib/query-keys";

import { ActiveBadge, QadmCatalogList } from "./QadmCatalogList";

export function InLifeAuditTypeListContent() {
  return (
    <QadmCatalogList<InLifeAuditTypeResponse>
      title="In-Life Audit Types"
      noun="in-life audit type"
      icon={<ClipboardList />}
      emptyTitle="No in-life audit types found"
      emptyHint="Create one to make it selectable on an in-life audit."
      searchPlaceholder="Search name or code…"
      columns={[
        {
          label: "Name",
          sortKey: "name",
          render: (t) => (
            <span className="block max-w-[20rem] truncate text-foreground" title={t.name}>
              {t.name}
            </span>
          ),
        },
        {
          label: "Code",
          sortKey: "code",
          render: (t) => <span className="font-mono text-xs text-muted-foreground">{t.code}</span>,
        },
        {
          label: "Sequence",
          sortKey: "sequence",
          render: (t) => <span className="text-xs text-muted-foreground">{t.sequence}</span>,
        },
        { label: "Status", sortKey: "is_active", render: (t) => <ActiveBadge active={t.is_active} /> },
      ]}
      sortAccessors={{
        name: (t) => t.name,
        code: (t) => t.code,
        sequence: (t) => t.sequence,
        is_active: (t) => (t.is_active ? 0 : 1),
      }}
      queryKey={(inactive, q) => queryKeys.qadm.inLifeAuditTypes.list(inactive, q)}
      invalidateKey={queryKeys.qadm.inLifeAuditTypes.all()}
      fetchRows={getInLifeAuditTypes}
      sortRows={(a, b) => a.sequence - b.sequence}
      rowHref={(t) => `/qadm/audits/in-life-audit-types/${t.id}`}
      rowLabel={(t) => t.name}
      pagerScope={IN_LIFE_AUDIT_TYPE_PAGER_SCOPE}
      newLabel="New In-Life Audit Type"
      newPath="/qadm/audits/in-life-audit-types/new"
      importPath="/qadm/audits/in-life-audit-types/import"
      bulkDelete={bulkDeleteInLifeAuditTypes}
    />
  );
}
