"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { FacilityReportPage } from "../../components/FacilityReportPage";

export default function FacilityRoomUsageReportPage() {
  return (
    <PermissionGate appId="facility" action="read" fallback={<AccessDenied />}>
      <FacilityReportPage
        title="Room Usage"
        subtitle="Rooms ranked by number of bookings in the selected period."
        path="room-usage"
        filename="facility-room-usage"
      />
    </PermissionGate>
  );
}
