"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { DocumentFormatForm } from "../../components/DocumentFormatForm";

export default function NewDocumentFormatPage() {
  return (
    <PermissionGate appId="qadm" action="report_dm_action" fallback={<AccessDenied />}>
      <DocumentFormatForm />
    </PermissionGate>
  );
}
