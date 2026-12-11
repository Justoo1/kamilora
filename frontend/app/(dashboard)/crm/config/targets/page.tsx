import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { TargetsConfig } from "../../components/TargetsConfig";

export default function TargetsConfigPage() {
  return (
    <PermissionGate
      appId="crm"
      action="configure"
      fallback={<AccessDenied message="Targets are set by CRM Managers. Ask one to set or change a target." />}
    >
      <TargetsConfig />
    </PermissionGate>
  );
}
