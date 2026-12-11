"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Pencil,
  Plus,
  RotateCw,
  Trash2,
  X,
} from "lucide-react";
import { queryKeys } from "@/lib/query-keys";
import {
  createSupplier,
  deleteSupplier,
  fetchSuppliers,
  updateSupplier,
  type ProductSupplier,
  type ProductSupplierPayload,
} from "@/lib/products";
import { getPartners } from "@/lib/partners";
import { ApiError } from "@/lib/api-client";
import { fieldErrorsFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";
import { useSettings } from "@/context/settings-context";
import { ProductCombobox } from "@/components/shared/ProductCombobox";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";

const inputCls = "rounded-lg border border-border px-3 py-2 text-sm";

/** One vendor price as the form holds it — every field as typed. */
export interface VendorPriceDraft {
  partner_id: string;
  product_code: string;
  product_name: string;
  min_qty: string;
  price: string;
  date_start: string;
  date_end: string;
  delay: string;
}

export const EMPTY_VENDOR_PRICE: VendorPriceDraft = {
  partner_id: "",
  product_code: "",
  product_name: "",
  min_qty: "0",
  price: "0",
  date_start: "",
  date_end: "",
  delay: "1",
};

/** "14.500000" → "14.5": the figure as typed, not the column's padding. */
function plainNumber(value: string): string {
  return value.includes(".") ? value.replace(/\.?0+$/, "") : value;
}

function draftFrom(row: ProductSupplier): VendorPriceDraft {
  return {
    partner_id: row.partner_id,
    product_code: row.product_code ?? "",
    product_name: row.product_name ?? "",
    min_qty: plainNumber(row.min_qty),
    price: plainNumber(row.price),
    date_start: row.date_start ?? "",
    date_end: row.date_end ?? "",
    delay: String(row.delay),
  };
}

/** What the API takes for one vendor price. */
export function vendorPricePayload(
  v: VendorPriceDraft,
): ProductSupplierPayload & { partner_id: string } {
  return {
    partner_id: v.partner_id,
    product_code: v.product_code.trim() || null,
    product_name: v.product_name.trim() || null,
    min_qty: v.min_qty,
    price: v.price,
    date_start: v.date_start || null,
    date_end: v.date_end || null,
    delay: Number(v.delay),
  };
}

/** The server's rules, checked before sending so every problem shows at once
 *  under its field (CB-18). */
export function vendorPriceErrors(v: VendorPriceDraft): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.partner_id) errors.partner_id = "Vendor is required.";
  if (v.price.trim() === "") errors.price = "Price is required.";
  else if (Number.isNaN(Number(v.price))) errors.price = "Price must be a number.";
  else if (Number(v.price) < 0) errors.price = "Price can't be negative.";
  if (v.min_qty.trim() !== "" && Number(v.min_qty) < 0)
    errors.min_qty = "Min Qty can't be negative.";
  if (v.delay.trim() === "" || !Number.isInteger(Number(v.delay)))
    errors.delay = "Lead Time must be a whole number of days.";
  else if (Number(v.delay) < 0) errors.delay = "Lead Time can't be negative.";
  if (v.date_start && v.date_end && v.date_end < v.date_start)
    errors.date_end = "To must be on or after From.";
  return errors;
}

type VendorOption = { value: string; label: string };

function useVendors(enabled: boolean): VendorOption[] {
  // Vendor picker filtered to partners with is_vendor (§8.9).
  const { data } = useQuery({
    queryKey: ["partners", "vendors-for-suppliers"],
    queryFn: () => getPartners({ is_vendor: true, size: 100 }),
    enabled,
  });
  return (data?.items ?? []).map((p) => ({ value: p.id, label: p.name }));
}

function FieldError({ message }: { message?: string }) {
  if (!message) return null;
  return <span className="text-xs text-destructive">{message}</span>;
}

/** The fields of one vendor price. Controlled: the caller owns the value,
 *  whether it is a row about to be sent with a new product, a new price, or
 *  an edit of a saved one. */
function VendorPriceFields({
  value,
  onChange,
  errors,
  vendors,
  productName,
  productCode,
  productPicker,
}: {
  value: VendorPriceDraft;
  onChange: (field: keyof VendorPriceDraft, next: string) => void;
  errors: FieldErrors;
  vendors: VendorOption[];
  productName?: string;
  productCode?: string;
  /** Only on the global pricelist, where the price is not on a product page. */
  productPicker?: React.ReactNode;
}) {
  /* Everything but vendor and price starts folded away. Eight fields of equal
     weight read as eight things you must answer, and the two named after the
     vendor read as a re-typing of the dropdown right beside them — which is
     what made this form feel like busywork. Only vendor and price are load
     bearing: replenishment needs somebody to buy from and a figure to buy at,
     and every other field here has a working default. An error on one of them
     opens it, so the message is never hidden. */
  const [showMore, setShowMore] = useState(false);
  const foldedError = ["product_code", "product_name", "min_qty", "delay", "date_start", "date_end"].some(
    (f) => errors[f],
  );
  const open = showMore || foldedError;

  return (
    <>
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium text-foreground">
          Vendor <span className="text-destructive">*</span>
        </span>
        <SearchableSelect
          className="w-56"
          value={value.partner_id}
          onChange={(v) => onChange("partner_id", v)}
          options={vendors}
          placeholder="Select vendor…"
        />
        <FieldError message={errors.partner_id} />
      </label>
      {productPicker}
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium text-foreground">
          Price <span className="text-destructive">*</span>
        </span>
        <input
          className={`${inputCls} w-28`}
          type="number"
          min="0"
          step="0.01"
          value={value.price}
          onChange={(e) => onChange("price", e.target.value)}
        />
        <FieldError message={errors.price} />
      </label>

      <button
        type="button"
        onClick={() => setShowMore((v) => !v)}
        aria-expanded={open}
        className="flex items-center gap-1 self-end pb-2 text-xs font-medium text-muted-foreground hover:text-foreground"
      >
        {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
        {open ? "Fewer options" : "More options"}
      </button>

      {open && (
        <div className="flex w-full flex-wrap items-end gap-3 border-t border-border pt-3">
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium text-foreground">Their code for this product</span>
            <input
              className={inputCls}
              maxLength={64}
              value={value.product_code}
              placeholder={productCode || "Ours"}
              onChange={(e) => onChange("product_code", e.target.value)}
            />
            <FieldError message={errors.product_code} />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium text-foreground">Their name for this product</span>
            <input
              className={inputCls}
              maxLength={255}
              value={value.product_name}
              placeholder={productName || "Ours"}
              onChange={(e) => onChange("product_name", e.target.value)}
            />
            <FieldError message={errors.product_name} />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium text-foreground">Min Qty</span>
            <input
              className={`${inputCls} w-24`}
              type="number"
              min="0"
              step="0.01"
              value={value.min_qty}
              onChange={(e) => onChange("min_qty", e.target.value)}
            />
            <FieldError message={errors.min_qty} />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium text-foreground">Lead Time (days)</span>
            <input
              className={`${inputCls} w-20`}
              type="number"
              min="0"
              step="1"
              value={value.delay}
              onChange={(e) => onChange("delay", e.target.value)}
            />
            <FieldError message={errors.delay} />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium text-foreground">From</span>
            <input
              className={inputCls}
              type="date"
              value={value.date_start}
              onChange={(e) => onChange("date_start", e.target.value)}
            />
            <FieldError message={errors.date_start} />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium text-foreground">To</span>
            <input
              className={inputCls}
              type="date"
              min={value.date_start || undefined}
              value={value.date_end}
              onChange={(e) => onChange("date_end", e.target.value)}
            />
            <FieldError message={errors.date_end} />
          </label>

          {/* Said once, here, because the two naming fields are the reason
              this form read as duplicated work: they are not the vendor's
              name and code, they are the vendor's words for OUR product. */}
          <p className="w-full max-w-prose text-xs text-muted-foreground">
            Their code and name are what this vendor calls the product on
            their own paperwork — printed on the order so they recognise it.
            Leave both blank to use ours. An empty date range means the
            price always applies; an end date in the past makes it count as
            no price at all.
          </p>
        </div>
      )}
    </>
  );
}

/** A vendor price being typed, with its own Save and Cancel — adding one to a
 *  saved product (or the global pricelist), or editing a saved one. */
function VendorPriceForm({
  label,
  initial,
  vendors,
  productName,
  productCode,
  needsProduct,
  pending,
  serverErrors,
  error,
  onReload,
  onSave,
  onCancel,
}: {
  label: string;
  initial: VendorPriceDraft;
  vendors: VendorOption[];
  productName?: string;
  productCode?: string;
  needsProduct: boolean;
  pending: boolean;
  serverErrors: FieldErrors;
  error: string | null;
  /** Offered when the save was refused because someone else saved first. */
  onReload?: () => void;
  onSave: (value: VendorPriceDraft, productTemplateId: string | null) => void;
  onCancel: () => void;
}) {
  const [value, setValue] = useState(initial);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [productPick, setProductPick] = useState<{ template_id: string; label: string } | null>(
    null,
  );
  const shown = { ...serverErrors, ...errors };

  const change = (field: keyof VendorPriceDraft, next: string) => {
    setValue((v) => ({ ...v, [field]: next }));
    setErrors((e) => {
      const rest = { ...e };
      delete rest[field];
      return rest;
    });
  };
  const save = () => {
    const found = vendorPriceErrors(value);
    if (needsProduct && !productPick) found.product = "Product is required.";
    setErrors(found);
    if (Object.keys(found).length === 0) onSave(value, productPick?.template_id ?? null);
  };

  return (
    <div
      role="group"
      aria-label={label}
      className="flex flex-wrap items-end gap-3 rounded-xl border border-border bg-muted/30 p-4"
    >
      {error && (
        <div className="flex w-full flex-wrap items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span className="flex-1">{error}</span>
          {onReload && (
            <button
              type="button"
              onClick={onReload}
              className="flex items-center gap-1 rounded-md border border-destructive/40 px-2 py-1 text-xs font-medium hover:bg-destructive/10"
            >
              <RotateCw className="size-3.5" />
              Reload
            </button>
          )}
        </div>
      )}
      <VendorPriceFields
        value={value}
        onChange={change}
        errors={shown}
        vendors={vendors}
        productName={productName}
        productCode={productCode}
        productPicker={
          needsProduct ? (
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium text-foreground">
                Product <span className="text-destructive">*</span>
              </span>
              {productPick ? (
                <span className="flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-2 text-sm">
                  {productPick.label}
                  <button
                    type="button"
                    aria-label="Clear product"
                    title="Clear product"
                    onClick={() => setProductPick(null)}
                  >
                    <X className="h-3.5 w-3.5 text-muted-foreground" />
                  </button>
                </span>
              ) : (
                <div className="w-64">
                  <ProductCombobox
                    onSelect={(r) => {
                      setProductPick({ template_id: r.product_tmpl_id, label: r.display_name });
                      setErrors((e) => {
                        const rest = { ...e };
                        delete rest.product;
                        return rest;
                      });
                    }}
                  />
                </div>
              )}
              <FieldError message={shown.product} />
            </label>
          ) : undefined
        }
      />
      <button
        type="button"
        onClick={save}
        disabled={pending}
        className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
      >
        Save
      </button>
      <button
        type="button"
        aria-label="Cancel"
        title="Cancel"
        onClick={onCancel}
        className="rounded-lg border border-border p-2 text-muted-foreground hover:bg-muted/50"
      >
        <X className="h-4 w-4" />
      </button>
    </div>
  );
}

/** Vendor pricelist editor (§8.9). With `templateId` it embeds on the
 *  product Purchase tab; without it, it is the global config surface. With
 *  `drafts` it is the Purchase tab of a product not saved yet: the prices are
 *  held here and sent with the product, so both are saved together. */
export function SupplierEditor({
  templateId,
  productName,
  productCode,
  drafts,
  onDraftsChange,
  draftErrors = {},
}: {
  templateId?: string;
  /** Our own name and code for this product. Only used as placeholders on the
   *  two "what does the vendor call it" fields, so they read as an override of
   *  something rather than as a second blank name to invent. */
  productName?: string;
  productCode?: string;
  drafts?: VendorPriceDraft[];
  onDraftsChange?: (rows: VendorPriceDraft[], changed?: { row: number; field: string }) => void;
  /** Errors for the draft rows, keyed `<row>.<field>`. */
  draftErrors?: FieldErrors;
}) {
  if (drafts && onDraftsChange) {
    return (
      <DraftVendorPrices
        rows={drafts}
        onChange={onDraftsChange}
        errors={draftErrors}
        productName={productName}
        productCode={productCode}
      />
    );
  }
  return (
    <SavedVendorPrices templateId={templateId} productName={productName} productCode={productCode} />
  );
}

/** Prices typed on a new product's form, sent with it on Save. */
function DraftVendorPrices({
  rows,
  onChange,
  errors,
  productName,
  productCode,
}: {
  rows: VendorPriceDraft[];
  onChange: (rows: VendorPriceDraft[], changed?: { row: number; field: string }) => void;
  errors: FieldErrors;
  productName?: string;
  productCode?: string;
}) {
  const vendors = useVendors(true);
  const rowErrors = (i: number): FieldErrors =>
    Object.fromEntries(
      Object.entries(errors)
        .filter(([k]) => k.startsWith(`${i}.`))
        .map(([k, v]) => [k.slice(String(i).length + 1), v]),
    );

  return (
    <div className="flex flex-col gap-3">
      {rows.map((row, i) => (
        <div
          key={i}
          role="group"
          aria-label={`Vendor price ${i + 1}`}
          className="flex flex-wrap items-end gap-3 rounded-xl border border-border bg-muted/30 p-4"
        >
          <VendorPriceFields
            value={row}
            onChange={(field, next) =>
              onChange(
                rows.map((r, j) => (j === i ? { ...r, [field]: next } : r)),
                { row: i, field },
              )
            }
            errors={rowErrors(i)}
            vendors={vendors}
            productName={productName}
            productCode={productCode}
          />
          <button
            type="button"
            aria-label={`Remove vendor price ${i + 1}`}
            title="Remove"
            onClick={() => onChange(rows.filter((_, j) => j !== i))}
            className="ml-auto rounded-lg border border-border p-2 text-muted-foreground hover:bg-muted/50 hover:text-destructive"
          >
            <Trash2 className="h-4 w-4" />
          </button>
        </div>
      ))}
      <div>
        <button
          type="button"
          onClick={() => onChange([...rows, { ...EMPTY_VENDOR_PRICE }])}
          className="flex items-center gap-2 rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90"
        >
          <Plus className="h-4 w-4" />
          Add Vendor Price
        </button>
      </div>
    </div>
  );
}

/** The prices already saved — on a product, or across the catalogue. */
function SavedVendorPrices({
  templateId,
  productName,
  productCode,
}: {
  templateId?: string;
  productName?: string;
  productCode?: string;
}) {
  const queryClient = useQueryClient();
  const perms = useAppPermissions("products");
  const { formatDate } = useSettings();
  const [showArchived, setShowArchived] = useState(false);
  const [creating, setCreating] = useState(false);
  /* The row being edited, as it was when Edit was clicked: its `updated_at`
     goes back with the save, so a save over someone else's newer one is
     refused instead of silently undoing it. */
  const [editing, setEditing] = useState<ProductSupplier | null>(null);
  // Bumped to start the open form again from fresh values (after Reload).
  const [formKey, setFormKey] = useState(0);
  const [removing, setRemoving] = useState<ProductSupplier | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [formFieldErrors, setFormFieldErrors] = useState<FieldErrors>({});
  const [stale, setStale] = useState(false);

  const params = {
    product_tmpl_id: templateId,
    include_archived: showArchived,
  };
  const { data: page, isLoading } = useQuery({
    queryKey: queryKeys.products.suppliers(params),
    queryFn: () => fetchSuppliers({ ...params, size: 100 }),
  });
  const listed = useVendors(creating || editing !== null);
  /* The vendor of the price being edited is always on offer, even before the
     list arrives or when it is not in the first hundred, so the form never
     opens reading "Select vendor…" over a price that has one. */
  const editingVendor = usePartnerName(editing?.partner_id);
  const vendors =
    editing && !listed.some((v) => v.value === editing.partner_id)
      ? [{ value: editing.partner_id, label: editingVendor ?? "…" }, ...listed]
      : listed;

  const afterChange = (tmplId: string | null) => {
    void queryClient.invalidateQueries({ queryKey: ["products", "suppliers"] });
    // The change is on the product's Audit Trail; refresh it in place (CB-25).
    if (tmplId) {
      window.dispatchEvent(
        new CustomEvent(SYNAPSE_CHATTER_EVENT, {
          detail: { res_model: "product.template", res_id: tmplId },
        }),
      );
    }
  };
  const closeForm = () => {
    setCreating(false);
    setEditing(null);
    setFormError(null);
    setFormFieldErrors({});
    setStale(false);
  };
  const onFormError = (err: unknown) => {
    setFormFieldErrors(fieldErrorsFrom(err));
    setStale(err instanceof ApiError && err.status === 409);
    setFormError(err instanceof ApiError ? err.message : "Save failed.");
  };

  const create = useMutation({
    mutationFn: ({ value, product }: { value: VendorPriceDraft; product: string | null }) =>
      createSupplier({
        ...vendorPricePayload(value),
        product_tmpl_id: templateId ?? product,
      }),
    onSuccess: (saved) => {
      closeForm();
      toast("Saved");
      afterChange(saved.product_tmpl_id);
    },
    onError: onFormError,
  });
  const update = useMutation({
    mutationFn: ({ row, value }: { row: ProductSupplier; value: VendorPriceDraft }) =>
      updateSupplier(row.id, {
        ...vendorPricePayload(value),
        expected_updated_at: row.updated_at,
      }),
    onSuccess: (saved) => {
      closeForm();
      toast("Saved");
      afterChange(saved.product_tmpl_id);
    },
    onError: onFormError,
  });
  const remove = useMutation({
    mutationFn: (row: ProductSupplier) => deleteSupplier(row.id),
    onSuccess: (_, row) => {
      setRemoving(null);
      afterChange(row.product_tmpl_id);
    },
  });

  /* Someone else saved this price after it was opened: fetch theirs and start
     the form again from it, so the next save is made knowingly. */
  const reload = async () => {
    if (!editing) return;
    await queryClient.refetchQueries({ queryKey: ["products", "suppliers"] });
    const fresh = queryClient
      .getQueryData<{ items: ProductSupplier[] }>(queryKeys.products.suppliers(params))
      ?.items.find((r) => r.id === editing.id);
    setFormError(null);
    setFormFieldErrors({});
    setStale(false);
    if (fresh) {
      setEditing(fresh);
      setFormKey((k) => k + 1);
    } else {
      closeForm();
    }
  };

  const rows = page?.items ?? [];
  const today = new Date().toISOString().slice(0, 10);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <label className="flex items-center gap-2 text-sm text-muted-foreground">
          <input
            type="checkbox"
            checked={showArchived}
            onChange={(e) => setShowArchived(e.target.checked)}
            className="rounded border-border"
          />
          Include archived-by-date (expired)
        </label>
        {perms.canCreate && !creating && !editing && (
          <button
            onClick={() => setCreating(true)}
            className="flex items-center gap-2 rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90"
          >
            <Plus className="h-4 w-4" />
            Add Vendor Price
          </button>
        )}
      </div>

      {creating && (
        <VendorPriceForm
          label="New vendor price"
          initial={EMPTY_VENDOR_PRICE}
          vendors={vendors}
          productName={productName}
          productCode={productCode}
          needsProduct={!templateId}
          pending={create.isPending}
          serverErrors={formFieldErrors}
          error={formError}
          onSave={(value, product) => create.mutate({ value, product })}
          onCancel={closeForm}
        />
      )}

      {editing && (
        <VendorPriceForm
          key={`${editing.id}-${formKey}`}
          label="Edit vendor price"
          initial={draftFrom(editing)}
          vendors={vendors}
          productName={productName}
          productCode={productCode}
          needsProduct={false}
          pending={update.isPending}
          serverErrors={formFieldErrors}
          error={formError}
          onReload={stale ? () => void reload() : undefined}
          onSave={(value) => update.mutate({ row: editing, value })}
          onCancel={closeForm}
        />
      )}

      <div className="overflow-x-auto rounded-xl border border-border bg-card shadow-sm">
        <table className="min-w-full divide-y divide-border text-sm">
          <thead className="bg-muted/30 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
            <tr>
              <th className="px-4 py-3">Vendor</th>
              {/* Whose words these are, said in the header — "Vendor Code /
                  Name" reads as the vendor's own code and name, which is the
                  one thing it is not. */}
              <th className="px-4 py-3">Their code / name for it</th>
              <th className="px-4 py-3 text-right">Min Qty</th>
              <th className="px-4 py-3 text-right">Price</th>
              <th className="px-4 py-3">Validity</th>
              <th className="px-4 py-3 text-right">Lead Time</th>
              <th className="px-4 py-3" />
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {isLoading && (
              <tr>
                <td colSpan={7} className="px-4 py-3">
                  <div className="h-5 animate-pulse rounded bg-muted" />
                </td>
              </tr>
            )}
            {!isLoading && rows.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-muted-foreground">
                  No vendor prices.
                </td>
              </tr>
            )}
            {rows.map((row: ProductSupplier) => {
              const expired = row.date_end !== null && row.date_end < today;
              return (
                <tr
                  key={row.id}
                  className={`${expired ? "opacity-60" : ""} ${editing?.id === row.id ? "bg-muted/40" : ""}`}
                >
                  <td className="px-4 py-3 font-medium text-foreground">
                    <VendorName partnerId={row.partner_id} />
                  </td>
                  <td className="max-w-[16rem] truncate px-4 py-3 text-muted-foreground">
                    {[row.product_code, row.product_name].filter(Boolean).join(" / ") || "—"}
                  </td>
                  <td className="px-4 py-3 text-right">{parseFloat(row.min_qty).toFixed(2)}</td>
                  <td className="px-4 py-3 text-right font-medium">
                    {parseFloat(row.price).toFixed(2)} {row.currency}
                  </td>
                  <td className="px-4 py-3 text-muted-foreground">
                    {row.date_start ? formatDate(row.date_start) : "…"} →{" "}
                    {row.date_end ? formatDate(row.date_end) : "…"}
                    {expired && (
                      <span className="ml-2 rounded bg-muted px-1.5 py-0.5 text-[10px] uppercase text-muted-foreground">
                        expired
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right text-muted-foreground">{row.delay}d</td>
                  <td className="whitespace-nowrap px-4 py-3 text-right">
                    {perms.canUpdate && (
                      <button
                        aria-label="Edit vendor price"
                        title="Edit"
                        disabled={creating || editing !== null}
                        onClick={() => setEditing(row)}
                        className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40"
                      >
                        <Pencil className="h-4 w-4" />
                      </button>
                    )}
                    {perms.canDelete && (
                      <button
                        aria-label="Remove vendor price"
                        title="Remove"
                        disabled={editing?.id === row.id}
                        onClick={() => setRemoving(row)}
                        className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-destructive disabled:opacity-40"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <ConfirmDialog
        open={removing !== null}
        title="Remove this vendor price?"
        message={
          removing && (
            <>
              <VendorName partnerId={removing.partner_id} /> at{" "}
              {parseFloat(removing.price).toFixed(2)} {removing.currency}
            </>
          )
        }
        confirmLabel="Remove"
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => removing && remove.mutate(removing)}
        onCancel={() => {
          setRemoving(null);
          remove.reset();
        }}
      />
    </div>
  );
}

function usePartnerName(partnerId: string | undefined): string | undefined {
  const { data } = useQuery({
    queryKey: queryKeys.partners.detail(partnerId ?? ""),
    queryFn: async () => {
      const { getPartner } = await import("@/lib/partners");
      return getPartner(partnerId!);
    },
    enabled: !!partnerId,
    staleTime: 5 * 60_000,
  });
  return data?.name;
}

function VendorName({ partnerId }: { partnerId: string }) {
  return <>{usePartnerName(partnerId) ?? "…"}</>;
}
