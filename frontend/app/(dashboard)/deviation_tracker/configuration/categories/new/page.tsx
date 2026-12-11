"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { CategoryForm } from "../../../components/CategoryForm";

export default function NewCategoryPage() {
  return (
    <PermissionGate appId="deviation_tracker" action="configure" fallback={<AccessDenied />}>
      <CategoryForm />
    </PermissionGate>
  );
}
