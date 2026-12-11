"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { queryKeys } from "@/lib/query-keys";

import {
  CatalogImportContent,
  type ImportColumn,
} from "../../../components/CatalogImportContent";

const COLUMNS: ImportColumn[] = [
  { key: "code", required: true, hint: "stable unique code, e.g. QA_REVIEW", example: "QA_REVIEW" },
  { key: "name", required: true, hint: "display name", example: "QA Review" },
  { key: "sequence", type: "int", hint: "sort order (whole number)", example: "10" },
  { key: "description", hint: "optional free text", example: "Routine QA review" },
  { key: "is_in_life", type: "bool", hint: "true/false — an in-life facility audit type", example: "false" },
];

export default function ImportAuditTypesPage() {
  return (
    <PermissionGate appId="qadm" action="configure" fallback={<AccessDenied />}>
      <CatalogImportContent
        resource="audit-types"
        title="Audit Types"
        noun="audit type"
        columns={COLUMNS}
        listPath="/qadm/audits/audit-types"
        listLabel="Audit Types"
        invalidateKey={queryKeys.qadm.auditTypes.all()}
        templateFilename="audit-types-import-template.csv"
      />
    </PermissionGate>
  );
}
