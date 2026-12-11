"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { WorkKindsContent } from "../../components/planner/WorkKindsContent";

export default function WorkKindsConfigPage() {
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <WorkKindsContent />
    </PermissionGate>
  );
}
