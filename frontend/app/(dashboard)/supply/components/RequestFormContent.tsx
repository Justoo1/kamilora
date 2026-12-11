"use client";

/**
 * New / edit item request.
 *
 * Odoo's form in three moves: pick a product, and the vendor, unit price and
 * product code fill from the cheapest supplier on file (its `_compute_vendor`
 * onchange, here `fetchPrefill`); say how many and by when; add a comment.
 * Everything prefilled can be overridden. A product with no supplier says so
 * in words and asks for a vendor and a price, rather than leaving two empty
 * fields that look filled.
 */

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, X } from "lucide-react";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { LookupPicker, type LookupOption } from "./LookupPicker";
import {
  CheckField,
  ErpInput,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import { useAuth } from "@/context/auth-context";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  createItemRequest,
  fetchItemRequest,
  fetchPrefill,
  LOCKED_STATES,
  lookupProducts,
  lookupStudies,
  lookupVendors,
  trimDecimal,
  updateItemRequest,
  type ItemRequest,
  type ItemRequestCreatePayload,
} from "@/lib/supply-ordering";

// The three lookups, shaped for the picker. Module-owned so a requester with
// no Products or Contacts right can still find what they are asking for.
async function searchProducts(q: string): Promise<LookupOption[]> {
  const hits = await lookupProducts(q);
  return hits
    .filter((h) => h.variant_id !== null)
    .map((h) => ({ id: h.variant_id as string, label: h.display_name, detail: h.default_code }));
}

async function searchVendors(q: string): Promise<LookupOption[]> {
  return (await lookupVendors(q)).map((v) => ({ id: v.id, label: v.name }));
}

async function searchStudies(q: string): Promise<LookupOption[]> {
  return (await lookupStudies(q)).map((s) => ({
    id: s.id,
    label: s.study_number ?? s.title,
    detail: s.study_number ? s.title : null,
  }));
}

const CRUMBS = [{ label: "Supply Ordering", href: "/supply/requests?view=board" }];

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

type PickedProduct = { id: string; name: string };

/** The request's own fields, as the form holds them. */
type Draft = {
  product: PickedProduct | null;
  quantity: string;
  dateNeeded: string;
  vendor: LookupOption | null;
  unitPrice: string;
  productCode: string;
  study: LookupOption | null;
  autoCreatePo: boolean;
  comments: string;
};

const EMPTY: Draft = {
  product: null,
  quantity: "1",
  dateNeeded: "",
  vendor: null,
  unitPrice: "",
  productCode: "",
  study: null,
  autoCreatePo: false,
  comments: "",
};

function draftFrom(request: ItemRequest): Draft {
  return {
    product: { id: request.product_id, name: request.product_name },
    quantity: trimDecimal(request.quantity),
    dateNeeded: request.date_needed,
    vendor: request.vendor_id
      ? { id: request.vendor_id, label: request.vendor_name ?? "" }
      : null,
    unitPrice: trimDecimal(request.unit_price),
    productCode: request.product_code ?? "",
    study: request.study_id
      ? {
          id: request.study_id,
          label: request.study_number ?? request.study_title ?? "",
          detail: request.study_number ? request.study_title : null,
        }
      : null,
    autoCreatePo: request.auto_create_po,
    comments: request.comments ?? "",
  };
}

/** The same rules the backend enforces, so the form refuses before the
 *  server has to. */
function validate(draft: Draft): Partial<Record<keyof Draft, string>> {
  const errors: Partial<Record<keyof Draft, string>> = {};
  if (!draft.product) errors.product = "Pick a product.";
  const qty = Number(draft.quantity);
  if (!draft.quantity || Number.isNaN(qty) || qty <= 0) {
    errors.quantity = "Quantity must be greater than zero.";
  }
  if (!draft.dateNeeded) errors.dateNeeded = "Say when it is needed.";
  else if (draft.dateNeeded < todayIso()) errors.dateNeeded = "Date needed cannot be in the past.";
  if (!draft.vendor) errors.vendor = "Pick a vendor.";
  const price = Number(draft.unitPrice);
  if (draft.unitPrice === "" || Number.isNaN(price) || price < 0) {
    errors.unitPrice = "Enter a unit price (0 if unknown).";
  }
  return errors;
}

export function RequestFormContent({ requestId }: { requestId?: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const perms = useAppPermissions("supply_ordering");
  const { state: auth } = useAuth();
  const myId = auth.status === "authenticated" ? auth.user.id : null;
  const editing = Boolean(requestId);

  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  // Which product the prefill ran for, so a vendor the user typed over is
  // not overwritten when the same product is re-selected.
  const [prefilledFor, setPrefilledFor] = useState<string | null>(null);
  const [prefillNote, setPrefillNote] = useState<string | null>(null);
  const [prefilling, setPrefilling] = useState(false);

  const { data: existing, isLoading: loadingExisting, isError: loadError } = useQuery({
    queryKey: queryKeys.supplyOrdering.detail(requestId ?? ""),
    queryFn: () => fetchItemRequest(requestId as string),
    enabled: editing,
  });

  useEffect(() => {
    if (existing) {
      setDraft(draftFrom(existing));
      setPrefilledFor(existing.product_id);
    }
  }, [existing]);

  const errors = useMemo(() => validate(draft), [draft]);
  const valid = Object.keys(errors).length === 0;
  const locked = existing ? !existing.can_edit : false;

  function patch(partial: Partial<Draft>) {
    setDraft((prev) => ({ ...prev, ...partial }));
  }

  async function pickProduct(option: LookupOption | null) {
    if (!option) return;
    const picked = { id: option.id, name: option.label };
    patch({ product: picked });
    if (prefilledFor === picked.id) return;
    setPrefilling(true);
    setPrefillNote(null);
    try {
      const prefill = await fetchPrefill({
        product_id: picked.id,
        quantity: Number(draft.quantity) > 0 ? draft.quantity : undefined,
      });
      setPrefilledFor(picked.id);
      if (prefill.has_supplier && prefill.vendor_id) {
        patch({
          vendor: { id: prefill.vendor_id, label: prefill.vendor_name ?? "" },
          unitPrice: trimDecimal(prefill.unit_price),
          productCode: prefill.product_code ?? "",
        });
        setPrefillNote(
          `Vendor, price and code filled from ${prefill.vendor_name ?? "the supplier"}'s price list. Change any of them if you know better.`,
        );
      } else {
        patch({ productCode: prefill.product_code ?? "" });
        setPrefillNote(
          "No supplier is on file for this product. Pick a vendor and enter a price (0 if unknown).",
        );
      }
    } catch (err) {
      setPrefillNote(messageFor(err));
    } finally {
      setPrefilling(false);
    }
  }

  async function submit() {
    setTouched(true);
    setSaveError(null);
    if (!valid || !draft.product || !draft.vendor) return;
    setSaving(true);
    const payload: ItemRequestCreatePayload = {
      product_id: draft.product.id,
      quantity: draft.quantity,
      date_needed: draft.dateNeeded,
      vendor_id: draft.vendor.id,
      unit_price: draft.unitPrice,
      product_code: draft.productCode || null,
      study_id: draft.study?.id ?? null,
      auto_create_po: draft.autoCreatePo,
      comments: draft.comments || null,
    };
    try {
      const saved = editing
        ? await updateItemRequest(requestId as string, payload)
        : await createItemRequest(payload);
      // The request page reads from the cache, which still holds the request
      // as it was before this save: put the saved one there and mark every
      // list and board stale, or the page shows the old quantity for 30 s.
      queryClient.setQueryData(queryKeys.supplyOrdering.detail(saved.id), saved);
      await queryClient.invalidateQueries({ queryKey: queryKeys.supplyOrdering.all() });
      router.push(`/supply/requests/${saved.id}`);
    } catch (err) {
      setSaveError(messageFor(err));
      setSaving(false);
    }
  }

  if (editing && loadingExisting) {
    return <div className="p-6 text-sm text-muted-foreground">Loading request…</div>;
  }
  if (editing && (loadError || !existing)) {
    return (
      <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        Could not load this request.
      </div>
    );
  }

  const title = editing ? `Edit ${existing?.name ?? "request"}` : "New Item Request";
  const show = (key: keyof Draft) => (touched ? errors[key] : undefined);

  return (
    <form
      className="flex h-full min-h-0 flex-col"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <PageHeader
        crumbs={CRUMBS}
        title={title}
        actions={
          <>
            <GhostButton onClick={() => router.back()} disabled={saving}>
              Cancel
            </GhostButton>
            <PrimaryButton type="submit" disabled={saving || locked || (touched && !valid)}>
              {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              {editing ? "Save changes" : "Submit request"}
            </PrimaryButton>
          </>
        }
      />

      {locked && existing && (
        <div className="mx-6 mt-4 rounded-md border border-border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
          {/* The server's refusals (services.update_item_request): its own
              sentence when the request is on an order or held in stock.
              Someone else's request is not "approved" just because this
              reader may not edit it (How-to Guide dry run, 2026-10-12). */}
          {existing.lock_reason
            ? existing.lock_reason
            : LOCKED_STATES.includes(existing.state)
              ? `${existing.name} is ${existing.state_label.toLowerCase()}; change the purchase order instead.`
              : existing.requester_id === myId
                ? `${existing.name} has been approved. Ask an approver to change it, or raise a new request.`
                : "Only the requester, or an approver, may edit this request."}
        </div>
      )}
      {saveError && (
        <div className="mx-6 mt-4 flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{saveError}</span>
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto bg-card">
        <FormSection heading="What" columns={2}>
          <Field label="Product" required className="md:col-span-2">
            {draft.product ? (
              <div className="flex items-center gap-2 rounded-md border border-border bg-background px-3 py-2 text-sm">
                <span className="flex-1 truncate" data-testid="picked-product">
                  {draft.product.name}
                </span>
                {!locked && (
                  <button
                    type="button"
                    aria-label="Clear product"
                    onClick={() => patch({ product: null })}
                    className="text-muted-foreground hover:text-foreground"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            ) : (
              <LookupPicker
                value={null}
                onChange={(option) => void pickProduct(option)}
                search={searchProducts}
                placeholder="Search purchasable products…"
                inputId="ir-product"
                autoFocus={!editing}
              />
            )}
            {show("product") && <p className="text-xs text-destructive">{errors.product}</p>}
            {(prefilling || prefillNote) && (
              <p className="text-xs text-muted-foreground" role="status">
                {prefilling ? "Looking up the supplier…" : prefillNote}
              </p>
            )}
          </Field>

          <Field label="Quantity" required htmlFor="ir-quantity">
            <ErpInput
              id="ir-quantity"
              type="number"
              min="0"
              step="any"
              value={draft.quantity}
              disabled={locked}
              onChange={(e) => patch({ quantity: e.target.value })}
            />
            {show("quantity") && <p className="text-xs text-destructive">{errors.quantity}</p>}
          </Field>

          <Field label="Date needed" required htmlFor="ir-date-needed">
            <ErpInput
              id="ir-date-needed"
              type="date"
              min={todayIso()}
              value={draft.dateNeeded}
              disabled={locked}
              onChange={(e) => patch({ dateNeeded: e.target.value })}
            />
            {show("dateNeeded") && (
              <p className="text-xs text-destructive">{errors.dateNeeded}</p>
            )}
          </Field>
        </FormSection>

        <FormSection heading="From whom" columns={3}>
          <Field label="Vendor" required htmlFor="ir-vendor">
            <LookupPicker
              inputId="ir-vendor"
              value={draft.vendor}
              onChange={(vendor) => patch({ vendor })}
              search={searchVendors}
              placeholder="Search vendors…"
              minChars={0}
              disabled={locked}
              error={show("vendor")}
            />
          </Field>
          <Field label="Unit price" required htmlFor="ir-unit-price">
            <ErpInput
              id="ir-unit-price"
              type="number"
              min="0"
              step="any"
              value={draft.unitPrice}
              disabled={locked}
              onChange={(e) => patch({ unitPrice: e.target.value })}
            />
            {show("unitPrice") && (
              <p className="text-xs text-destructive">{errors.unitPrice}</p>
            )}
          </Field>
          <Field label="Product code" htmlFor="ir-product-code" help="The vendor's catalogue number.">
            <ErpInput
              id="ir-product-code"
              value={draft.productCode}
              disabled={locked}
              onChange={(e) => patch({ productCode: e.target.value })}
            />
          </Field>
        </FormSection>

        <FormSection heading="For" columns={2}>
          <Field label="Study" htmlFor="ir-study" help="Optional. Links the cost to a study.">
            <LookupPicker
              inputId="ir-study"
              value={draft.study}
              onChange={(study) => patch({ study })}
              search={searchStudies}
              placeholder="Search studies…"
              minChars={0}
              disabled={locked}
            />
          </Field>
          {/* Odoo showed "Auto Create PO upon Approval" to its Manager group only. */}
          {perms.has("auto_po") && (
            <CheckField
              label="Create the purchase order on approval"
              help="One RFQ to this vendor, with this one line, the moment the request is approved."
              checked={draft.autoCreatePo}
              disabled={locked}
              onChange={(autoCreatePo) => patch({ autoCreatePo })}
            />
          )}
          <Field label="Comments" className="md:col-span-2" help="Size, colour, catalogue page, why — whatever the approver and purchasing need to know.">
            <RichTextEditor
              value={draft.comments}
              onChange={(comments) => patch({ comments })}
              disabled={locked}
              placeholder="Anything the approver or purchasing should know…"
              minHeightClass="min-h-[6rem]"
            />
          </Field>
        </FormSection>
      </div>
    </form>
  );
}
