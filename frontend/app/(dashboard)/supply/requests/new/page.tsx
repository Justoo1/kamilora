import { RequestFormContent } from "../../components/RequestFormContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function NewItemRequestPage() {
  return (
    <PermissionGate appId="supply_ordering" action="create" fallback={<AccessDenied />}>
      <RequestFormContent />
    </PermissionGate>
  );
}
