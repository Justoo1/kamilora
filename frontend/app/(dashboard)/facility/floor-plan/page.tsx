"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { FloorPlanContent } from "../components/FloorPlanContent";

export default function FacilityFloorPlanPage() {
  // `read`, not `manage_config`: ERP-530's read-only view mode is for every
  // Facility role. The editing affordances are gated inside the component.
  return (
    <PermissionGate appId="facility" action="read" fallback={<AccessDenied />}>
      <FloorPlanContent />
    </PermissionGate>
  );
}
