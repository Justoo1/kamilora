"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { SubstanceImportContent } from "../components/SubstanceImportContent";

/** Anyone who can create a substance can import them. */
export default function ImportSubstancesPage() {
  return (
    <PermissionGate appId="substance_tracker" action="create" fallback={<AccessDenied />}>
      <SubstanceImportContent />
    </PermissionGate>
  );
}
