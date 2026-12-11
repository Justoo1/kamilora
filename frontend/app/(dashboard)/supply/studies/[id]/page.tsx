"use client";

import { useParams } from "next/navigation";
import { StudyExpenseDetailContent } from "../../components/StudyExpenseDetailContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function StudyExpenseDetailPage() {
  const { id } = useParams();
  return (
    <PermissionGate appId="supply_ordering" action="read" fallback={<AccessDenied />}>
      <StudyExpenseDetailContent studyId={id as string} />
    </PermissionGate>
  );
}
