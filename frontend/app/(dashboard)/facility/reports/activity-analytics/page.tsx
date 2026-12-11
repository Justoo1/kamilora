"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { ActivityAnalyticsContent } from "../../components/ActivityAnalyticsContent";

export default function FacilityActivityAnalyticsPage() {
  return (
    <PermissionGate appId="facility" action="read" fallback={<AccessDenied />}>
      <ActivityAnalyticsContent />
    </PermissionGate>
  );
}
