"use client";

/**
 * A Cost Estimate's full record.
 *
 * Follows the Projects / chem_inventory detail-page pattern: every field
 * is always editable (not locked behind an Edit button), draft/dirty-state
 * tracked client-side, Save/Discard in the header, PATCH sends only changed
 * fields plus `expected_version`.
 *
 * Two staged views, per the Odoo source's own reveal (§Build Costing):
 * before `is_generated`, only Study Type + Quotation Product + "Build
 * Costing" show; the number, tabs and totals only exist once it has run.
 *
 * `partner_id`/`quotation_product_id` carry no denormalized name in
 * `CostEstimateResponse`, so their display labels are resolved once per
 * loaded version with a small async seeding effect (not synchronously
 * during render, since resolving them needs a network round trip) rather
 * than the chem_inventory page's purely-synchronous `draftFrom`.
 */

import { use, useEffect, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, X } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PartnerCombobox } from "@/components/shared/PartnerCombobox";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { QuotationProductPicker } from "@/components/pt-costing/QuotationProductPicker";
import {
  ErpInput,
  ErpSelect,
  ErpTextarea,
  Field,
  FormSection,
  PageHeader,
  PrimaryButton,
  GhostButton,
  StatusPill,
  TabRow,
} from "@/components/erp";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { getPartner } from "@/lib/partners";
import { fetchProductVariant } from "@/lib/products";
import {
  buildCosting,
  createQuotation,
  fetchCostEstimate,
  fetchCostTypes,
  reviseCostEstimate,
  updateCostEstimate,
  updateQuotation,
  type CostEstimate,
  type CostEstimateUpdateInput,
} from "@/lib/pt-costing";
import { BreakdownDialog } from "./BreakdownDialog";
import { CostDetailTab } from "./CostDetailTab";
import { PricingCompilationTab } from "./PricingCompilationTab";
import { RevisionsTab } from "./RevisionsTab";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

interface HeaderDraft {
  description: string;
  comments: string;
  costTypeId: string;
  manHourRate: string;
  adjPercentage: string;
  profitMargin: string;
  pk: string;
}

function draftFrom(estimate: CostEstimate): HeaderDraft {
  return {
    description: estimate.description ?? "",
    comments: estimate.comments ?? "",
    costTypeId: estimate.cost_type_id,
    manHourRate: estimate.man_hour_rate ?? "",
    adjPercentage: estimate.adj_percentage,
    profitMargin: estimate.profit_margin ?? "",
    pk: estimate.pk ?? "",
  };
}

type Ref = { id: string; name: string };

function CostEstimateDetailContent({ id }: { id: string }) {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"main" | "revisions">("main");
  const [showBreakdown, setShowBreakdown] = useState(false);
  const [confirmRevise, setConfirmRevise] = useState(false);

  const { data: estimate, isLoading } = useQuery({
    queryKey: queryKeys.ptCosting.estimates.detail(id),
    queryFn: () => fetchCostEstimate(id),
  });
  const { data: costTypes = [] } = useQuery({
    queryKey: queryKeys.ptCosting.costTypes(),
    queryFn: fetchCostTypes,
    staleTime: 5 * 60 * 1000,
  });
  const costType = costTypes.find((t) => t.id === estimate?.cost_type_id) ?? null;
  const isPk = costType?.is_pk ?? false;

  // Seeded asynchronously (not synchronously during render, like
  // chem_inventory's own `draftFrom` can — partner/product names need a
  // network round trip to resolve from an id alone) whenever the server
  // hands back a newer version.
  const [seeded, setSeeded] = useState<{
    version: number;
    draft: HeaderDraft;
    partner: Ref | null;
    product: Ref | null;
  } | null>(null);

  useEffect(() => {
    if (!estimate) return;
    if (seeded?.version === estimate.version) return;
    let cancelled = false;
    (async () => {
      const [partner, variant] = await Promise.all([
        estimate.partner_id ? getPartner(estimate.partner_id).catch(() => null) : null,
        estimate.quotation_product_id
          ? fetchProductVariant(estimate.quotation_product_id).catch(() => null)
          : null,
      ]);
      if (cancelled) return;
      setSeeded({
        version: estimate.version,
        draft: draftFrom(estimate),
        partner: partner ? { id: partner.id, name: partner.name } : null,
        product: variant
          ? { id: variant.id, name: variant.display_name || variant.template?.name || "Product" }
          : null,
      });
    })();
    return () => {
      cancelled = true;
    };
  }, [estimate, seeded?.version]);

  const draft = seeded?.draft ?? null;
  const partner = seeded?.partner ?? null;
  const product = seeded?.product ?? null;

  function setDraft(update: (current: HeaderDraft) => HeaderDraft) {
    setSeeded((current) => (current ? { ...current, draft: update(current.draft) } : current));
  }
  function setPartner(next: Ref | null) {
    setSeeded((current) => (current ? { ...current, partner: next } : current));
  }
  function setProduct(next: Ref | null) {
    setSeeded((current) => (current ? { ...current, product: next } : current));
  }

  const isDraftState = estimate?.state === "draft";

  const changedPayload: CostEstimateUpdateInput = {};
  if (estimate && draft) {
    if (draft.description !== (estimate.description ?? ""))
      changedPayload.description = draft.description || null;
    if (draft.comments !== (estimate.comments ?? ""))
      changedPayload.comments = draft.comments || null;
    if ((partner?.id ?? null) !== estimate.partner_id)
      changedPayload.partner_id = partner?.id ?? null;
    if (draft.costTypeId !== estimate.cost_type_id)
      changedPayload.cost_type_id = draft.costTypeId;
    if ((product?.id ?? "") !== estimate.quotation_product_id && product)
      changedPayload.quotation_product_id = product.id;
    if (draft.manHourRate !== (estimate.man_hour_rate ?? ""))
      changedPayload.man_hour_rate = draft.manHourRate || null;
    if (draft.adjPercentage !== estimate.adj_percentage)
      changedPayload.adj_percentage = draft.adjPercentage;
    if (draft.profitMargin !== (estimate.profit_margin ?? ""))
      changedPayload.profit_margin = draft.profitMargin || null;
    if (draft.pk !== (estimate.pk ?? "")) changedPayload.pk = draft.pk || null;
  }
  const isDirty = Object.keys(changedPayload).length > 0;

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.ptCosting.estimates.all() });
  }
  function refetchEstimate() {
    qc.invalidateQueries({ queryKey: queryKeys.ptCosting.estimates.detail(id) });
  }

  const save = useMutation({
    mutationFn: () => {
      if (!estimate) throw new Error("Nothing to save");
      return updateCostEstimate(id, { ...changedPayload, expected_version: estimate.version });
    },
    onSuccess: (updated) => {
      setError(null);
      qc.setQueryData(queryKeys.ptCosting.estimates.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const build = useMutation({
    mutationFn: () => buildCosting(id),
    onSuccess: (updated) => {
      setError(null);
      qc.setQueryData(queryKeys.ptCosting.estimates.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const createQuote = useMutation({
    mutationFn: () => createQuotation(id),
    onSuccess: (updated) => {
      setError(null);
      qc.setQueryData(queryKeys.ptCosting.estimates.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const updateQuote = useMutation({
    mutationFn: () => updateQuotation(id),
    onSuccess: (updated) => {
      setError(null);
      qc.setQueryData(queryKeys.ptCosting.estimates.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const revise = useMutation({
    mutationFn: () => reviseCostEstimate(id),
    onSuccess: (updated) => {
      setError(null);
      qc.setQueryData(queryKeys.ptCosting.estimates.detail(id), updated);
      qc.invalidateQueries({ queryKey: queryKeys.ptCosting.estimates.revisions(id) });
      invalidate();
      setConfirmRevise(false);
    },
    onError: (err) => setError(messageFor(err)),
  });

  if (isLoading || !estimate || !draft) {
    return <div className="p-6 text-sm text-muted-foreground">Loading cost estimate…</div>;
  }

  const netTotal = isPk ? estimate.totals.study_total_cost : estimate.totals.net_total;

  // ── Pre-build staged view ───────────────────────────────────────────────
  if (!estimate.is_generated) {
    return (
      <div className="flex flex-col h-full overflow-auto">
        <PageHeader
          crumbs={[{ label: "Cost Estimates", href: "/pt-costing/cost-estimates" }]}
          title="New Cost Estimate"
          status={<StatusPill tone="neutral">Draft — not built</StatusPill>}
        />
        {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
        <FormSection heading="Before you build">
          <Field label="Study Type" required>
            <ErpSelect
              value={draft.costTypeId}
              onChange={(e) => setDraft((d) => ({ ...d, costTypeId: e.target.value }))}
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
            </ErpSelect>
          </Field>
          <Field label="Quotation Product" required>
            <QuotationProductPicker value={product} onChange={setProduct} />
          </Field>
        </FormSection>
        <div className="flex items-center gap-2 px-6 py-4">
          <PermissionGate appId="pt_costing" action="update">
            <PrimaryButton
              onClick={() => build.mutate()}
              disabled={isDirty || !draft.costTypeId || !product || build.isPending}
            >
              {build.isPending ? "Building…" : "Build Costing"}
            </PrimaryButton>
          </PermissionGate>
          <Button
            variant="outline"
            onClick={() => save.mutate()}
            disabled={!isDirty || save.isPending}
          >
            {save.isPending ? "Saving…" : "Save"}
          </Button>
          {isDirty && (
            <span className="text-xs text-amber-600 dark:text-amber-400">
              unsaved changes — save before building
            </span>
          )}
        </div>
      </div>
    );
  }

  // ── Full record ──────────────────────────────────────────────────────────
  return (
    <div className="flex flex-col h-full overflow-auto">
      <PageHeader
        crumbs={[{ label: "Cost Estimates", href: "/pt-costing/cost-estimates" }]}
        title={estimate.name}
        status={
          <StatusPill
            tone={
              estimate.state === "locked" ? "good" : estimate.state === "cancel" ? "warn" : "neutral"
            }
          >
            {estimate.state === "draft" ? "Draft" : estimate.state === "locked" ? "Locked" : "Cancelled"}
          </StatusPill>
        }
        actions={
          <div className="flex items-center gap-2">
            <PrimaryButton onClick={() => save.mutate()} disabled={!isDirty || save.isPending}>
              {save.isPending ? "Saving…" : "Save"}
            </PrimaryButton>
            <GhostButton
              onClick={() => setSeeded({ version: estimate.version, draft: draftFrom(estimate), partner, product })}
              disabled={!isDirty || save.isPending}
            >
              Discard
            </GhostButton>
            {!isPk && (
              <GhostButton onClick={() => setShowBreakdown(true)}>View Breakdown</GhostButton>
            )}
            {estimate.is_quoted && estimate.rel_sale_order_id && (
              <Link
                href={`/sales/${estimate.rel_sale_order_id}`}
                className="text-xs text-primary hover:underline"
              >
                View Quotation
              </Link>
            )}
            {!estimate.is_quoted && (
              <PermissionGate appId="pt_costing" action="create">
                <GhostButton
                  onClick={() => createQuote.mutate()}
                  disabled={
                    createQuote.isPending ||
                    !estimate.partner_id ||
                    (!isPk && (estimate.direct_lines.length === 0 || estimate.task_lines.length === 0))
                  }
                >
                  {createQuote.isPending ? "Creating…" : "Create Quotation"}
                </GhostButton>
              </PermissionGate>
            )}
            {estimate.revised && (
              <PermissionGate appId="pt_costing" action="update">
                <GhostButton onClick={() => updateQuote.mutate()} disabled={updateQuote.isPending}>
                  {updateQuote.isPending ? "Updating…" : "Update Quotation"}
                </GhostButton>
              </PermissionGate>
            )}
            {estimate.state === "locked" && !estimate.is_revised && (
              <PermissionGate appId="pt_costing" action="update">
                <GhostButton onClick={() => setConfirmRevise(true)}>Revision</GhostButton>
              </PermissionGate>
            )}
          </div>
        }
      />

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}

      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card">
        <span className="text-xs text-muted-foreground">
          {isDirty ? "Unsaved changes" : "All changes saved"}
          {estimate.is_revised && " · historical revision copy (read-only)"}
        </span>
        <div className="text-right">
          <div className="text-xs text-muted-foreground">
            {isPk ? "Study Total Cost" : "Total Cost Estimate"}
          </div>
          <div className="text-xl font-bold text-foreground tabular-nums">
            {estimate.currency} {Number(netTotal ?? 0).toFixed(2)}
          </div>
        </div>
      </div>

      <FormSection columns={2}>
        <Field label="Description" className="md:col-span-2">
          <ErpTextarea
            value={draft.description}
            disabled={!isDraftState}
            onChange={(e) => setDraft((d) => ({ ...d, description: e.target.value }))}
            rows={3}
            placeholder="Text entered here will print to the quotation description column"
          />
        </Field>
        <Field label="Customer">
          <PartnerCombobox value={partner} onChange={setPartner} disabled={!isDraftState} />
        </Field>
        <Field label="Study Type">
          <ErpSelect
            value={draft.costTypeId}
            disabled={!isDraftState}
            onChange={(e) => setDraft((d) => ({ ...d, costTypeId: e.target.value }))}
          >
            {costTypes.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </ErpSelect>
        </Field>
        <Field label="Assumptions / Comments" className="md:col-span-2">
          <ErpTextarea
            value={draft.comments}
            disabled={!isDraftState}
            onChange={(e) => setDraft((d) => ({ ...d, comments: e.target.value }))}
            rows={3}
          />
        </Field>
        <Field label="Cost per Man Hour" help={estimate.man_hour_rate === null ? "Manager+ only." : undefined}>
          {estimate.man_hour_rate === null ? (
            <ErpInput value="—" disabled />
          ) : (
            <PermissionGate
              appId="pt_costing"
              action="configure"
              fallback={<ErpInput value={draft.manHourRate} disabled />}
            >
              <ErpInput
                value={draft.manHourRate}
                onChange={(e) => setDraft((d) => ({ ...d, manHourRate: e.target.value }))}
                inputMode="decimal"
              />
            </PermissionGate>
          )}
        </Field>
        <Field
          label="General Price Adjustment %"
          help="Super User only. Adjustment amount is computed server-side."
        >
          <div className="flex items-center gap-2">
            <PermissionGate
              appId="pt_costing"
              action="adjust"
              fallback={<ErpInput value={draft.adjPercentage} disabled />}
            >
              <ErpInput
                value={draft.adjPercentage}
                onChange={(e) => setDraft((d) => ({ ...d, adjPercentage: e.target.value }))}
                inputMode="decimal"
              />
            </PermissionGate>
            <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
              = {estimate.currency} {Number(estimate.totals.adjustment).toFixed(2)}
            </span>
          </div>
        </Field>
      </FormSection>

      <TabRow
        tabs={[
          { key: "main" as const, label: isPk ? "Cost Detail" : "Pricing Compilation" },
          { key: "revisions" as const, label: "Revisions" },
        ]}
        value={tab}
        onChange={setTab}
      />

      {tab === "main" ? (
        isPk ? (
          <CostDetailTab
            estimateId={id}
            currency={estimate.currency}
            profitMargin={draft.profitMargin}
            onProfitMarginChange={(v) => setDraft((d) => ({ ...d, profitMargin: v }))}
            pk={draft.pk}
            onPkChange={(v) => setDraft((d) => ({ ...d, pk: v }))}
            modelLines={estimate.pk_model_lines}
            expenseLines={estimate.pk_expense_lines}
            sampleLines={estimate.pk_sample_lines}
            productionLines={estimate.pk_production_lines}
            totals={estimate.totals}
            readOnly={!isDraftState}
            onChanged={refetchEstimate}
          />
        ) : (
          <PricingCompilationTab
            estimateId={id}
            currency={estimate.currency}
            directLines={estimate.direct_lines}
            taskLines={estimate.task_lines}
            totals={estimate.totals}
            readOnly={!isDraftState}
            onChanged={refetchEstimate}
          />
        )
      ) : (
        <RevisionsTab estimateId={id} />
      )}

      <div className="p-6">
        <h2 className="text-sm font-semibold text-foreground mb-1">Audit Trail</h2>
        <div className="border-b border-border mb-4" />
        <Chatter resModel="cost_estimate" resId={id} />
      </div>

      <BreakdownDialog estimateId={id} open={showBreakdown} onClose={() => setShowBreakdown(false)} />

      <ConfirmDialog
        open={confirmRevise}
        title="Revise this estimate"
        message="This locks the current numbers as a historical copy and reopens this estimate as a new draft revision. Continue?"
        confirmLabel="Revise"
        destructive={false}
        pending={revise.isPending}
        error={revise.error ? messageFor(revise.error) : null}
        onCancel={() => setConfirmRevise(false)}
        onConfirm={() => revise.mutate()}
      />
    </div>
  );
}

function ErrorBanner({ message, onDismiss }: { message: string; onDismiss: () => void }) {
  return (
    <div className="flex items-start gap-2 mx-6 mt-3 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
      <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
      <span className="flex-1">{message}</span>
      <button onClick={onDismiss} aria-label="Dismiss">
        <X className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}

export default function CostEstimateDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  return (
    <PermissionGate appId="pt_costing" action="read" fallback={<AccessDenied />}>
      <CostEstimateDetailContent id={id} />
    </PermissionGate>
  );
}
