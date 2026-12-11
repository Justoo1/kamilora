import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { StagesConfig } from "../../components/StagesConfig";

export default function StagesConfigPage() {
  return (
    <PermissionGate
      appId="crm"
      action="configure"
      fallback={<AccessDenied message="Pipeline stages are managed by CRM Managers. Ask one to add or change a stage." />}
    >
      <StagesConfig />
    </PermissionGate>
  );
}
