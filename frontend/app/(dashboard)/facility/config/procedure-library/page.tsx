"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { ProcedureLibraryContent } from "../../components/planner/ProcedureLibraryContent";

export default function ProcedureLibraryConfigPage() {
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <ProcedureLibraryContent />
    </PermissionGate>
  );
}
