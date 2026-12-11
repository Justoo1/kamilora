"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { AuditForm } from "../../components/AuditForm";

export default function NewAuditPage() {
  return (
    <PermissionGate appId="qadm" action="create_audit" fallback={<AccessDenied />}>
      <AuditForm />
    </PermissionGate>
  );
}
