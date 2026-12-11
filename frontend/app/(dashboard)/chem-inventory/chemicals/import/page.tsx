"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ChemicalImportContent } from "../components/ChemicalImportContent";

/** Anyone who can create a chemical can import them. */
export default function ImportChemicalsPage() {
  return (
    <PermissionGate appId="chem_inventory" action="create" fallback={<AccessDenied />}>
      <ChemicalImportContent />
    </PermissionGate>
  );
}
