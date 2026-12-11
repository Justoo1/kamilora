"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { NewPlanningContent } from "../../components/planner/NewPlanningContent";

export default function NewPlanningPage() {
  return (
    <PermissionGate appId="facility" action="plan" fallback={<AccessDenied />}>
      <NewPlanningContent />
    </PermissionGate>
  );
}
