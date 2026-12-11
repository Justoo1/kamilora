import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConsultantFormContent } from "../components/ConsultantFormContent";

export default function NewConsultantPage() {
  return (
    <PermissionGate appId="consultant_management" action="create" fallback={<AccessDenied />}>
      <ConsultantFormContent mode="create" />
    </PermissionGate>
  );
}
