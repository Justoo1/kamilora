"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { FacilityReportPage } from "../../components/FacilityReportPage";

export default function FacilityCheckOutReportPage() {
  return (
    <PermissionGate appId="facility" action="read" fallback={<AccessDenied />}>
      <FacilityReportPage
        title="Check-Out Detail"
        subtitle="Reservations departing in the selected period."
        path="check-out-detail"
        filename="facility-check-out-detail"
      />
    </PermissionGate>
  );
}
