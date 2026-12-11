"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { PlannerSettingsContent } from "../../components/planner/PlannerSettingsContent";

export default function PlannerSettingsConfigPage() {
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <PlannerSettingsContent />
    </PermissionGate>
  );
}
