"use client";

import { useParams } from "next/navigation";
import { RequestFormContent } from "../../../components/RequestFormContent";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

export default function EditItemRequestPage() {
  const { id } = useParams();
  return (
    <PermissionGate appId="supply_ordering" action="update" fallback={<AccessDenied />}>
      <RequestFormContent requestId={id as string} />
    </PermissionGate>
  );
}
