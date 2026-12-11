import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { TeamsContent } from "../components/TeamsContent";

export default function TeamsPage() {
  return (
    <PermissionGate appId="crm" action="read" fallback={<AccessDenied />}>
      <TeamsContent />
    </PermissionGate>
  );
}
