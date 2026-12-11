"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ProductTemplateForm } from "../components/ProductTemplateForm";

export default function NewProductPage() {
  return (
    <PermissionGate appId="products" action="create" fallback={<AccessDenied />}>
      <ProductTemplateForm mode="create" />
    </PermissionGate>
  );
}
