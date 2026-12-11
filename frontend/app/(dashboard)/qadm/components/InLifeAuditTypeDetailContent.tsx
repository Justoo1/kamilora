"use client";

import { AuditCatalogDetail } from "./AuditCatalogEditor";

export function InLifeAuditTypeDetailContent({ typeId }: { typeId: string }) {
  return <AuditCatalogDetail kind="inLife" id={typeId} />;
}
