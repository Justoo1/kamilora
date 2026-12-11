"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { StaffAvailabilityContent } from "../../components/planner/StaffAvailabilityContent";

export default function StaffAvailabilityConfigPage() {
  return (
    <PermissionGate appId="facility" action="plan" fallback={<AccessDenied />}>
      <StaffAvailabilityContent />
    </PermissionGate>
  );
}
