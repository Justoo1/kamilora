"use client";

import { useParams } from "next/navigation";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { FindingForm } from "../../../../components/FindingForm";

export default function NewFindingPage() {
  const { id } = useParams<{ id: string }>();
  return (
    <PermissionGate appId="qadm" action="manage_findings" fallback={<AccessDenied />}>
      <FindingForm auditId={id} />
    </PermissionGate>
  );
}
