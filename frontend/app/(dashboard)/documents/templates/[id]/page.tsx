"use client";

import { useParams } from "next/navigation";
import { TemplateFormContent } from "../../components/TemplateFormContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function TemplatePage() {
  const { id } = useParams();
  return (
    <PermissionGate appId="document_management" action="read" fallback={<AccessDenied />}>
      <TemplateFormContent templateId={id as string} />
    </PermissionGate>
  );
}
