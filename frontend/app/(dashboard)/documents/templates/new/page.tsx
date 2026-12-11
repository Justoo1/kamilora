import { TemplateFormContent } from "../../components/TemplateFormContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function NewTemplatePage() {
  return (
    <PermissionGate appId="document_management" action="configure" fallback={<AccessDenied />}>
      <TemplateFormContent />
    </PermissionGate>
  );
}
