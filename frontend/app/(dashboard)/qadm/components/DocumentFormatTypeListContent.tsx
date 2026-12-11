"use client";

import { ListChecks } from "lucide-react";

import {
  bulkDeleteDocumentFormatTypes,
  getDocumentFormatTypes,
  DOCUMENT_FORMAT_TYPE_PAGER_SCOPE,
  type DocumentFormatTypeResponse,
} from "@/lib/qadm";
import { queryKeys } from "@/lib/query-keys";

import { ActiveBadge, QadmCatalogList } from "./QadmCatalogList";

// "Document Format Types" everywhere — menu, page title, breadcrumbs —
// replacing the "Report Format Types" menu label (QADM-BUG-19).
export function DocumentFormatTypeListContent() {
  return (
    <QadmCatalogList<DocumentFormatTypeResponse>
      title="Document Format Types"
      noun="document format type"
      icon={<ListChecks />}
      emptyTitle="No document format types found"
      emptyHint="Create a document format type to define the checklist a document format follows."
      searchPlaceholder="Search name…"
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
          label: "Standard Time Frame",
          sortKey: "standard_time_frame_days",
          render: (t) => (
            <span className="text-xs text-muted-foreground">{t.standard_time_frame_days} days</span>
          ),
        },
        {
          label: "Tasks",
          sortKey: "tasks",
          render: (t) => <span className="text-xs text-muted-foreground">{t.tasks.length}</span>,
        },
        { label: "Status", sortKey: "is_active", render: (t) => <ActiveBadge active={t.is_active} /> },
      ]}
      sortAccessors={{
        name: (t) => t.name,
        standard_time_frame_days: (t) => t.standard_time_frame_days,
        tasks: (t) => t.tasks.length,
        is_active: (t) => (t.is_active ? 0 : 1),
      }}
      queryKey={(inactive, q) => queryKeys.qadm.documentFormatTypes.list(inactive, q)}
      invalidateKey={queryKeys.qadm.documentFormatTypes.all()}
      fetchRows={getDocumentFormatTypes}
      rowHref={(t) => `/qadm/document-formats/format-types/${t.id}`}
      rowLabel={(t) => t.name}
      pagerScope={DOCUMENT_FORMAT_TYPE_PAGER_SCOPE}
      newLabel="New Document Format Type"
      newPath="/qadm/document-formats/format-types/new"
      importPath="/qadm/document-formats/format-types/import"
      bulkDelete={bulkDeleteDocumentFormatTypes}
    />
  );
}
