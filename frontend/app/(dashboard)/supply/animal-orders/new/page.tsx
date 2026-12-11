import { AnimalOrderFormContent } from "../../components/AnimalOrderFormContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function NewAnimalOrderPage() {
  return (
    <PermissionGate appId="supply_ordering" action="create" fallback={<AccessDenied />}>
      <AnimalOrderFormContent />
    </PermissionGate>
  );
}
