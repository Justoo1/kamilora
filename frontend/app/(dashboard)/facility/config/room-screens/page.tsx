"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { RoomScreensContent } from "../../components/planner/RoomScreensContent";

export default function RoomScreensConfigPage() {
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <RoomScreensContent />
    </PermissionGate>
  );
}
