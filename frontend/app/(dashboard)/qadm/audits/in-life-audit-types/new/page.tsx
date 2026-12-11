"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { InLifeAuditTypeForm } from "../../../components/InLifeAuditTypeForm";

export default function NewInLifeAuditTypePage() {
  return (
    <PermissionGate appId="qadm" action="configure" fallback={<AccessDenied />}>
      <InLifeAuditTypeForm />
    </PermissionGate>
  );
}
