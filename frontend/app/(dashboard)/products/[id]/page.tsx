"use client";

import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle } from "lucide-react";
import { queryKeys } from "@/lib/query-keys";
import { getProductTemplate } from "@/lib/products";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ProductTemplateForm } from "../components/ProductTemplateForm";

function ProductDetailContent() {
  const params = useParams();
  const id = params.id as string;

  const { data: template, isLoading, isError } = useQuery({
    queryKey: queryKeys.products.template(id),
    queryFn: () => getProductTemplate(id),
    staleTime: 0,
  });

  if (isLoading)
    return <div className="p-6 text-sm text-muted-foreground">Loading product…</div>;
  if (isError || !template)
    return (
      <div className="m-6 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
        <AlertCircle className="h-4 w-4" />
        Product not found.
      </div>
    );

  // Key on the concurrency stamp so external edits re-seed the form draft.
  return (
    <ProductTemplateForm
      key={`${template.id}-${template.product_variant_count}`}
      mode="edit"
      template={template}
    />
  );
}

export default function ProductDetailPage() {
  return (
    <PermissionGate appId="products" action="read" fallback={<AccessDenied />}>
      <ProductDetailContent />
    </PermissionGate>
  );
}
