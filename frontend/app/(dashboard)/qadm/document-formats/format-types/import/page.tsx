"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { queryKeys } from "@/lib/query-keys";

import {
  CatalogImportContent,
  type ImportColumn,
} from "../../../components/CatalogImportContent";

const COLUMNS: ImportColumn[] = [
  { key: "name", required: true, hint: "unique display name, e.g. TK, DFA", example: "TK" },
  { key: "standard_time_frame_days", type: "int", required: true, hint: "standard time frame in days (whole number)", example: "30" },
];

export default function ImportDocumentFormatTypesPage() {
  return (
    <PermissionGate appId="qadm" action="configure" fallback={<AccessDenied />}>
      <CatalogImportContent
        resource="document-format-types"
        title="Document Format Types"
        noun="document format type"
        columns={COLUMNS}
        listPath="/qadm/document-formats/format-types"
        listLabel="Document Format Types"
        invalidateKey={queryKeys.qadm.documentFormatTypes.all()}
        templateFilename="document-format-types-import-template.csv"
      />
    </PermissionGate>
  );
}
