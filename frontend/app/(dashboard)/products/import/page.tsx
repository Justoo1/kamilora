"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ProductImportContent } from "../components/ProductImportContent";

/** Anyone who can create a product can import them: every Inventory role. */
export default function ImportProductsPage() {
  return (
    <PermissionGate appId="products" action="create" fallback={<AccessDenied />}>
      <ProductImportContent />
    </PermissionGate>
  );
}
