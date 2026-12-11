"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { FacilityReportPage } from "../../components/FacilityReportPage";

export default function FacilityCheckInReportPage() {
  return (
    <PermissionGate appId="facility" action="read" fallback={<AccessDenied />}>
      <FacilityReportPage
        title="Check-In Detail"
        subtitle="Reservations arriving in the selected period."
        path="check-in-detail"
        filename="facility-check-in-detail"
      />
    </PermissionGate>
  );
}
