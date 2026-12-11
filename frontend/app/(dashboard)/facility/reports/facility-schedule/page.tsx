"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { FacilityReportPage } from "../../components/FacilityReportPage";

export default function FacilityScheduleReportPage() {
  return (
    <PermissionGate appId="facility" action="read" fallback={<AccessDenied />}>
      <FacilityReportPage
        title="Facility Schedule"
        subtitle="A printable day-by-day schedule, with room and personnel assignments, optionally narrowed to one room or person."
        path="calendar-print"
        filename="facility-schedule"
        roomSelector="optional"
        personnelSelector
      />
    </PermissionGate>
  );
}
