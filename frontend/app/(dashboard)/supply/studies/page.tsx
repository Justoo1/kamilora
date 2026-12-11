import { Suspense } from "react";
import { StudyExpensesContent } from "../components/StudyExpensesContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function StudyExpensesPage() {
  return (
    <PermissionGate appId="supply_ordering" action="read" fallback={<AccessDenied />}>
      <Suspense fallback={null}>
        <StudyExpensesContent />
      </Suspense>
    </PermissionGate>
  );
}
