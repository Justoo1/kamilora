"use client";

import { useParams } from "next/navigation";
import { AnimalOrderFormContent } from "../../../components/AnimalOrderFormContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function EditAnimalOrderPage() {
  const { id } = useParams();
  return (
    <PermissionGate appId="supply_ordering" action="update" fallback={<AccessDenied />}>
      <AnimalOrderFormContent orderId={id as string} />
    </PermissionGate>
  );
}
