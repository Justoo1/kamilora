"use client";

import { ClipboardList } from "lucide-react";

import {
  bulkDeleteAuditTypes,
  getAuditTypes,
  AUDIT_TYPE_PAGER_SCOPE,
  type AuditTypeResponse,
} from "@/lib/qadm";
import { queryKeys } from "@/lib/query-keys";

import { ActiveBadge, QadmCatalogList } from "./QadmCatalogList";

export function AuditTypeListContent() {
  return (
    <QadmCatalogList<AuditTypeResponse>
      title="Audit Types"
      noun="audit type"
      icon={<ClipboardList />}
      emptyTitle="No audit types found"
      emptyHint="Create an audit type to make it selectable when scoping a new audit."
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
        {
          label: "In-Life",
          sortKey: "is_in_life",
          render: (t) => (
            <span className="text-xs text-muted-foreground">{t.is_in_life ? "Yes" : "No"}</span>
          ),
        },
        { label: "Status", sortKey: "is_active", render: (t) => <ActiveBadge active={t.is_active} /> },
      ]}
      sortAccessors={{
        name: (t) => t.name,
        code: (t) => t.code,
        sequence: (t) => t.sequence,
        is_in_life: (t) => (t.is_in_life ? "Yes" : "No"),
        is_active: (t) => (t.is_active ? 0 : 1),
      }}
      queryKey={(inactive, q) => queryKeys.qadm.auditTypes.list(inactive, q)}
      invalidateKey={queryKeys.qadm.auditTypes.all()}
      fetchRows={getAuditTypes}
      sortRows={(a, b) => a.sequence - b.sequence}
      rowHref={(t) => `/qadm/audits/audit-types/${t.id}`}
      rowLabel={(t) => t.name}
      pagerScope={AUDIT_TYPE_PAGER_SCOPE}
      newLabel="New Audit Type"
      newPath="/qadm/audits/audit-types/new"
      importPath="/qadm/audits/audit-types/import"
      bulkDelete={bulkDeleteAuditTypes}
    />
  );
}
