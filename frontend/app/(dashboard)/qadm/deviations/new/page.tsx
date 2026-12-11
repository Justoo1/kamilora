"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { DeviationForm } from "../../components/DeviationForm";

export default function NewDeviationPage() {
  return (
    <PermissionGate appId="qadm" action="deviation_report" fallback={<AccessDenied />}>
      <DeviationForm />
    </PermissionGate>
  );
}
