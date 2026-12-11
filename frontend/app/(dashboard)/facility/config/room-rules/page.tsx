"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { RoomRulesContent } from "../../components/planner/RoomRulesContent";

export default function RoomRulesConfigPage() {
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <RoomRulesContent />
    </PermissionGate>
  );
}
