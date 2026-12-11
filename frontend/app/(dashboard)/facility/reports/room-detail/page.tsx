"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { FacilityReportPage } from "../../components/FacilityReportPage";

export default function FacilityRoomDetailReportPage() {
  return (
    <PermissionGate appId="facility" action="read" fallback={<AccessDenied />}>
      <FacilityReportPage
        title="Room Reservation Detail"
        subtitle="One room's identity plus its reservation history over a date range."
        path="room-detail"
        filename="facility-room-detail"
        roomSelector="required"
      />
    </PermissionGate>
  );
}
