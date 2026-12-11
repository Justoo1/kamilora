"use client";

import { useParams } from "next/navigation";
import { RequestDetailContent } from "../../components/RequestDetailContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function ItemRequestDetailPage() {
  const { id } = useParams();
  return (
    <PermissionGate appId="supply_ordering" action="read" fallback={<AccessDenied />}>
      <RequestDetailContent requestId={id as string} />
    </PermissionGate>
  );
}
