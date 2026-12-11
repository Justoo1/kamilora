import { Suspense } from "react";
import { TemplatesContent } from "../components/TemplatesContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function DocumentTemplatesPage() {
  return (
    <PermissionGate appId="document_management" action="read" fallback={<AccessDenied />}>
      <Suspense fallback={null}>
        <TemplatesContent />
      </Suspense>
    </PermissionGate>
  );
}
