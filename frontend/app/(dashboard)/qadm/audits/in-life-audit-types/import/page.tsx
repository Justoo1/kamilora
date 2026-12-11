"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { queryKeys } from "@/lib/query-keys";

import {
  CatalogImportContent,
  type ImportColumn,
} from "../../../components/CatalogImportContent";

const COLUMNS: ImportColumn[] = [
  { key: "code", required: true, hint: "stable unique code", example: "ROOM_INSPECTION" },
  { key: "name", required: true, hint: "display name", example: "Room Inspection" },
  { key: "sequence", type: "int", hint: "sort order (whole number)", example: "10" },
  { key: "description", hint: "optional free text", example: "" },
];

export default function ImportInLifeAuditTypesPage() {
  return (
    <PermissionGate appId="qadm" action="configure" fallback={<AccessDenied />}>
      <CatalogImportContent
        resource="in-life-audit-types"
        title="In-Life Audit Types"
        noun="in-life audit type"
        columns={COLUMNS}
        listPath="/qadm/audits/in-life-audit-types"
        listLabel="In-Life Audit Types"
        invalidateKey={queryKeys.qadm.inLifeAuditTypes.all()}
        templateFilename="in-life-audit-types-import-template.csv"
      />
    </PermissionGate>
  );
}
