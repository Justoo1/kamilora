"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { ReservationFormContent } from "../../components/ReservationFormContent";

export default function NewReservationPage() {
  return (
    <PermissionGate appId="facility" action="create" fallback={<AccessDenied />}>
      <ReservationFormContent mode="create" />
    </PermissionGate>
  );
}
