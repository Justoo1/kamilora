import { Suspense } from "react";
import { AnimalOrdersContent } from "../components/AnimalOrdersContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function AnimalOrdersPage() {
  return (
    <PermissionGate appId="supply_ordering" action="read" fallback={<AccessDenied />}>
      <Suspense fallback={null}>
        <AnimalOrdersContent />
      </Suspense>
    </PermissionGate>
  );
}
