"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { DocumentFormatTypeForm } from "../../../components/DocumentFormatTypeForm";

export default function NewDocumentFormatTypePage() {
  return (
    <PermissionGate appId="qadm" action="configure" fallback={<AccessDenied />}>
      <DocumentFormatTypeForm />
    </PermissionGate>
  );
}
