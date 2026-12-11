"use client";

import { useParams } from "next/navigation";
import { PurchaseOrderDetailContent } from "../../components/PurchaseOrderDetailContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function PurchaseOrderDetailPage() {
  const { id } = useParams();
  const orderId = id as string;

  return (
    <PermissionGate appId="purchase" action="read" fallback={<AccessDenied />}>
      <PurchaseOrderDetailContent orderId={orderId} />
    </PermissionGate>
  );
}
