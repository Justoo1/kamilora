"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { GlpSubsectionForm } from "../../../components/GlpSubsectionForm";

export default function NewGlpSubsectionPage() {
  return (
    <PermissionGate appId="deviation_tracker" action="configure" fallback={<AccessDenied />}>
      <GlpSubsectionForm />
    </PermissionGate>
  );
}
