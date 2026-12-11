import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { MyActivitiesContent } from "../components/MyActivitiesContent";

export default function MyActivitiesPage() {
  return (
    <PermissionGate appId="crm" action="read" fallback={<AccessDenied />}>
      <MyActivitiesContent />
    </PermissionGate>
  );
}
