"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { RoomListContent } from "../../components/RoomListContent";

export default function RoomsConfigPage() {
  return (
    <PermissionGate appId="facility" action="manage_config" fallback={<AccessDenied />}>
      <RoomListContent />
    </PermissionGate>
  );
}
