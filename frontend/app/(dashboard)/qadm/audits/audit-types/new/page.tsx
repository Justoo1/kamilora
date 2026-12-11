"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { AuditTypeForm } from "../../../components/AuditTypeForm";

export default function NewAuditTypePage() {
  return (
    <PermissionGate appId="qadm" action="configure" fallback={<AccessDenied />}>
      <AuditTypeForm />
    </PermissionGate>
  );
}
