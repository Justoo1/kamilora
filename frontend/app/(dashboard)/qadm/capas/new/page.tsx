"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { CapaForm } from "../../components/CapaForm";

export default function NewCapaPage() {
  return (
    <PermissionGate appId="qadm" action="capa_manage" fallback={<AccessDenied />}>
      <CapaForm />
    </PermissionGate>
  );
}
