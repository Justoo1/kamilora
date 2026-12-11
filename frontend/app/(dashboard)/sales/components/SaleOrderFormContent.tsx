"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Loader2, AlertCircle, X } from "lucide-react";

import { createSaleOrder, type SaleOrderInvoiceScheduleLineCreatePayload } from "@/lib/sales";
import { getPartners } from "@/lib/partners";
import { fetchInvoiceScheduleTemplates } from "@/lib/study-radar";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { useSettings } from "@/context/settings-context";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { isRichTextEmpty } from "@/lib/rich-text";

// ── helpers ────────────────────────────────────────────────────────────────

function Field({
  label,
  required,
  children,
}: {
  label: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs font-medium text-muted-foreground">
        {label}
        {required && <span className="text-destructive ml-0.5">*</span>}
      </label>
      {children}
    </div>
  );
}

function addDays(isoDate: string, days: number): string {
  const d = new Date(`${isoDate}T00:00:00`);
  d.setDate(d.getDate() + days);
  return d.toISOString().split("T")[0];
}

/** Mirrors `SaleOrderInvoiceScheduleLineCreate.percentage`'s `gt=0, le=100` bound. */
function isValidPercentage(value: string): boolean {
  const n = parseFloat(value);
  return Number.isFinite(n) && n > 0 && n <= 100;
}

function scheduleTotal(lines: { percentage: string }[]): number {
  return lines.reduce((sum, line) => sum + (parseFloat(line.percentage) || 0), 0);
}

const inputCls =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

function SectionCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{title}</h2>
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

// ── component ──────────────────────────────────────────────────────────────

export function SaleOrderFormContent() {
  const router = useRouter();
  const qc = useQueryClient();

  const today = new Date().toISOString().split("T")[0];

  const [partnerId, setPartnerId] = useState("");
  const [dateOrder, setDateOrder] = useState(today);
  const { defaultCurrency, expirationDurationDays = 90, defaultTermsAndConditions = "" } =
    useSettings();
  // null = not yet touched by the user — Expiration Date defaults to
  // Order Date + expiration_duration and keeps tracking it as either
  // changes, right up until the user edits the field themselves.
  const [manualValidityDate, setManualValidityDate] = useState<string | null>(null);
  const validityDate =
    manualValidityDate ?? (dateOrder ? addDays(dateOrder, expirationDurationDays) : "");
  const [currencyOverride, setCurrencyOverride] = useState<string | null>(null);
  const currency = currencyOverride ?? defaultCurrency;
  // Same "null = untouched" pattern as Expiration Date: Notes defaults to
  // the company's Default Terms and Conditions but stays a fully editable
  // rich-text field — the user's own edit always wins once they make one.
  const [manualNote, setManualNote] = useState<string | null>(null);
  const note = manualNote ?? defaultTermsAndConditions;
  const [studySale, setStudySale] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const { data: partnersData } = useQuery({
    queryKey: queryKeys.partners.list({ is_customer: true, size: 100 }),
    queryFn: () => getPartners({ is_customer: true, size: 100 }),
    staleTime: 5 * 60 * 1000,
  });
  const partners = partnersData?.items ?? [];

  const {
    data: scheduleTemplates = [],
    isLoading: scheduleTemplatesLoading,
    isError: scheduleTemplatesErrored,
  } = useQuery({
    queryKey: queryKeys.studyRadar.config.invoiceTemplates({}),
    queryFn: () => fetchInvoiceScheduleTemplates(),
    enabled: studySale,
    staleTime: 5 * 60 * 1000,
  });

  // Same "null = untouched" pattern as Expiration Date and Notes: Invoice
  // Schedule defaults from Projects' own Invoice Schedule Config, but any
  // add/remove/edit the user makes replaces the default from then on.
  const [manualScheduleLines, setManualScheduleLines] =
    useState<SaleOrderInvoiceScheduleLineCreatePayload[] | null>(null);
  const defaultScheduleLines: SaleOrderInvoiceScheduleLineCreatePayload[] = [...scheduleTemplates]
    .sort((a, b) => a.sequence - b.sequence)
    .map((t) => ({ stage_id: t.id, stage_name: t.name, percentage: t.percentage }));
  const scheduleLines = manualScheduleLines ?? defaultScheduleLines;

  function toggleStudySale(checked: boolean) {
    setStudySale(checked);
    // Toggling off and back on starts the default over, rather than keeping
    // an edited schedule around unseen while the checkbox is off.
    setManualScheduleLines(null);
  }

  const scheduleTotalPct = scheduleTotal(scheduleLines);
  const scheduleIncomplete =
    studySale && scheduleLines.length > 0 && Math.abs(scheduleTotalPct - 100) > 0.001;

  const availableStages = scheduleTemplates.filter(
    (t) => !scheduleLines.some((line) => line.stage_id === t.id)
  );

  function addScheduleLine(stageId: string) {
    const stage = scheduleTemplates.find((t) => t.id === stageId);
    if (!stage) return;
    setManualScheduleLines([
      ...scheduleLines,
      { stage_id: stage.id, stage_name: stage.name, percentage: stage.percentage },
    ]);
  }

  function updateSchedulePercentage(index: number, percentage: string) {
    setManualScheduleLines(
      scheduleLines.map((line, i) => (i === index ? { ...line, percentage } : line))
    );
  }

  function removeScheduleLine(index: number) {
    setManualScheduleLines(scheduleLines.filter((_, i) => i !== index));
  }

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () =>
      createSaleOrder({
        partner_id: partnerId,
        date_order: dateOrder,
        validity_date: validityDate || null,
        currency: currency || undefined,
        note: isRichTextEmpty(note) ? null : note,
        study_sale: studySale,
        invoice_schedule_lines: studySale && scheduleLines.length > 0 ? scheduleLines : undefined,
      }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: queryKeys.sales.all() });
      router.push(`/sales/${created.id}`);
    },
  });

  // A quotation cannot expire before it was raised. Mirrors the API rule.
  const datesOutOfOrder = Boolean(validityDate && dateOrder && validityDate < dateOrder);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!partnerId) { setFormError("Customer is required."); return; }
    if (!dateOrder) { setFormError("Order date is required."); return; }
    if (datesOutOfOrder) {
      setFormError("Expiration date cannot be earlier than the order date.");
      return;
    }
    if (scheduleIncomplete) {
      setFormError(
        `The invoice schedule totals ${scheduleTotalPct.toFixed(2)}%, not 100%. Adjust the lines so they add up to exactly 100%.`
      );
      return;
    }
    setFormError(null);
    save();
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full">

      {/* Sticky header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Sales / New</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">New Quotation</h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => router.back()}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving || datesOutOfOrder || scheduleIncomplete}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {saving && <Loader2 className="size-3.5 animate-spin" />}
            Save
          </button>
        </div>
      </div>

      {/* Scrollable body */}
      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">

        {(formError ?? saveError) && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError ?? saveError?.message}
          </div>
        )}

        <SectionCard title="General Information">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Customer" required>
              <select
                value={partnerId}
                onChange={(e) => setPartnerId(e.target.value)}
                className={cn(inputCls, "cursor-pointer")}
              >
                <option value="">Select a customer…</option>
                {partners.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            </Field>

            <Field label="Order Date" required>
              <input
                type="date"
                value={dateOrder}
                onChange={(e) => setDateOrder(e.target.value)}
                className={inputCls}
              />
            </Field>

            <Field label="Expiration Date">
              <input
                type="date"
                value={validityDate}
                min={dateOrder || undefined}
                onChange={(e) => setManualValidityDate(e.target.value)}
                className={cn(inputCls, datesOutOfOrder && "border-destructive/50 focus:ring-destructive")}
              />
              {datesOutOfOrder && (
                <p className="text-xs text-destructive">
                  Expiration cannot be earlier than the order date.
                </p>
              )}
            </Field>

            <Field label="Currency">
              <input
                type="text"
                value={currency}
                onChange={(e) => setCurrencyOverride(e.target.value)}
                placeholder="e.g. USD"
                className={inputCls}
              />
            </Field>
          </div>

          <div className="pb-4">
            <label className="flex items-start gap-2.5 rounded-lg border border-border bg-muted/10 px-3 py-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={studySale}
                onChange={(e) => toggleStudySale(e.target.checked)}
                className="mt-0.5 size-3.5 accent-primary shrink-0"
              />
              <span className="flex flex-col gap-0.5">
                <span className="text-sm font-medium text-foreground">Study Sale</span>
                <span className="text-xs text-muted-foreground">
                  This order originates a Projects study. Its Invoice
                  Schedule below defaults from Projects&apos;s Invoice
                  Schedule Config and can still be adjusted here.
                </span>
              </span>
            </label>
          </div>
        </SectionCard>

        {studySale && (
          <SectionCard title="Invoice Schedule">
            <div className="py-4 flex flex-col gap-3">
              {scheduleTemplatesLoading && (
                <p className="text-xs text-muted-foreground">Loading the default schedule…</p>
              )}
              {scheduleTemplatesErrored && (
                <p className="text-xs text-muted-foreground">
                  Couldn&apos;t load the default schedule from Projects. You can still add one
                  after saving.
                </p>
              )}
              {!scheduleTemplatesLoading && !scheduleTemplatesErrored && scheduleLines.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  No billing stages configured in Projects. You can add the schedule after
                  saving.
                </p>
              )}

              {scheduleLines.map((line, index) => (
                <div key={`${line.stage_id}-${index}`} className="flex items-center gap-2">
                  <span className="flex-1 text-sm text-foreground">{line.stage_name}</span>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    step="0.01"
                    value={line.percentage}
                    onChange={(e) => updateSchedulePercentage(index, e.target.value)}
                    className={cn(
                      inputCls,
                      "w-24 text-right",
                      !isValidPercentage(line.percentage) && "border-destructive/50 focus:ring-destructive"
                    )}
                  />
                  <span className="text-xs text-muted-foreground w-4">%</span>
                  <button
                    type="button"
                    onClick={() => removeScheduleLine(index)}
                    className="rounded-md p-1 text-muted-foreground hover:bg-muted/50 hover:text-destructive transition-colors"
                    aria-label={`Remove ${line.stage_name}`}
                  >
                    <X className="size-3.5" />
                  </button>
                </div>
              ))}

              {availableStages.length > 0 && (
                <div className="pt-1">
                  <SearchableSelect
                    value=""
                    onChange={(stageId) => addScheduleLine(stageId)}
                    options={availableStages.map((s) => ({ value: s.id, label: s.name }))}
                    placeholder="Add a billing stage…"
                  />
                </div>
              )}

              {scheduleLines.length > 0 && (
                <div
                  className={cn(
                    "flex items-center justify-between pt-2 border-t border-border text-xs font-medium",
                    scheduleIncomplete ? "text-destructive" : "text-emerald-600"
                  )}
                >
                  <span>
                    {scheduleIncomplete
                      ? scheduleTotalPct > 100
                        ? `Exceeds 100% by ${(scheduleTotalPct - 100).toFixed(2)}% — reduce a line.`
                        : `${(100 - scheduleTotalPct).toFixed(2)}% remaining — add more or adjust the lines.`
                      : "The billing stages add up to 100%."}
                  </span>
                  <span>Total: {scheduleTotalPct.toFixed(2)}%</span>
                </div>
              )}
            </div>
          </SectionCard>
        )}

        <SectionCard title="Notes">
          <div className="py-4">
            <RichTextEditor
              value={note}
              onChange={(html) => setManualNote(html)}
              placeholder="Internal notes or terms…"
            />
          </div>
        </SectionCard>

      </div>
    </form>
  );
}
