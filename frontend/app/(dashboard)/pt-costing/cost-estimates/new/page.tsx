"use client";

/**
 * Book a Cost Estimate.
 *
 * Deliberately small — Study Type, Quotation Product, an optional Customer
 * and Description are all `CostEstimateCreate` takes. Everything else (the
 * Pricing Compilation / Cost Detail tables) only exists after "Build
 * Costing", which the detail page's own staged reveal handles.
 */

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertCircle } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PartnerCombobox, type PartnerRef } from "@/components/shared/PartnerCombobox";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { QuotationProductPicker } from "@/components/pt-costing/QuotationProductPicker";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { createCostEstimate, fetchCostTypes } from "@/lib/pt-costing";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function NewCostEstimateForm() {
  const router = useRouter();

  const { data: costTypes = [] } = useQuery({
    queryKey: queryKeys.ptCosting.costTypes(),
    queryFn: fetchCostTypes,
    staleTime: 5 * 60 * 1000,
  });

  const [costTypeId, setCostTypeId] = useState("");
  const [quotationProduct, setQuotationProduct] = useState<{ id: string; name: string } | null>(
    null,
  );
  const [partner, setPartner] = useState<PartnerRef | null>(null);
  const [description, setDescription] = useState("");
  const [showValidation, setShowValidation] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const missing: string[] = [];
  if (!costTypeId) missing.push("Study Type");
  if (!quotationProduct) missing.push("Quotation Product");
  const ready = missing.length === 0;

  const create = useMutation({
    mutationFn: () =>
      createCostEstimate({
        cost_type_id: costTypeId,
        quotation_product_id: quotationProduct!.id,
        partner_id: partner?.id ?? null,
        description: description.trim() || null,
      }),
    onSuccess: (estimate) => router.push(`/pt-costing/cost-estimates/${estimate.id}`),
    onError: (err) => setError(messageFor(err)),
  });

  return (
    <div className="flex flex-col h-full overflow-auto">
      <div className="flex items-center gap-2 px-4 py-2 border-b border-border bg-card/50 shrink-0 text-sm">
        <Link href="/pt-costing/cost-estimates" className="text-muted-foreground hover:text-primary">
          Cost Estimates
        </Link>
        <span className="text-muted-foreground">/</span>
        <span className="text-foreground font-medium">New estimate</span>
      </div>

      <form
        className="p-6 max-w-xl space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          setShowValidation(true);
          if (ready) create.mutate();
        }}
      >
        <div>
          <label htmlFor="pt-cost-type" className="block text-xs font-medium text-muted-foreground mb-1">
            Study Type <span className="text-destructive">*</span>
          </label>
          <select
            id="pt-cost-type"
            value={costTypeId}
            onChange={(e) => setCostTypeId(e.target.value)}
            className="w-full h-9 rounded-md border border-border bg-background px-3 text-sm"
          >
            <option value="">—</option>
            {costTypes
              .filter((t) => t.active)
              .map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                  {t.is_pk ? " (Pharmacokinetics)" : ""}
                </option>
              ))}
          </select>
        </div>

        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">
            Quotation Product <span className="text-destructive">*</span>
          </label>
          <QuotationProductPicker value={quotationProduct} onChange={setQuotationProduct} />
        </div>

        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">Customer</label>
          <PartnerCombobox value={partner} onChange={setPartner} />
        </div>

        <div>
          <label htmlFor="pt-description" className="block text-xs font-medium text-muted-foreground mb-1">
            Description
          </label>
          <textarea
            id="pt-description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={3}
            placeholder="Text entered here will print to the quotation description column"
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
          />
        </div>

        {showValidation && !ready && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>Fill in required fields first: {missing.join(", ")}.</span>
          </div>
        )}
        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="flex items-center gap-2 pt-2">
          <Button type="submit" disabled={create.isPending}>
            {create.isPending ? "Creating…" : "Create estimate"}
          </Button>
          <Button type="button" variant="outline" asChild>
            <Link href="/pt-costing/cost-estimates">Cancel</Link>
          </Button>
        </div>
      </form>
    </div>
  );
}

export default function NewCostEstimatePage() {
  return (
    <PermissionGate appId="pt_costing" action="create" fallback={<AccessDenied />}>
      <NewCostEstimateForm />
    </PermissionGate>
  );
}
