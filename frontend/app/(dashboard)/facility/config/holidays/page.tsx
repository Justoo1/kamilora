"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { HolidaysContent } from "../../components/planner/HolidaysContent";

export default function HolidaysConfigPage() {
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <HolidaysContent />
    </PermissionGate>
  );
}
