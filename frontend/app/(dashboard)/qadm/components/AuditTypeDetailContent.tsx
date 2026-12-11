"use client";

import { AuditCatalogDetail } from "./AuditCatalogEditor";

export function AuditTypeDetailContent({ auditTypeId }: { auditTypeId: string }) {
  return <AuditCatalogDetail kind="audit" id={auditTypeId} />;
}
