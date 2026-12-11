"use client";

import { useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  AlertCircle,
  ChevronDown,
  Copy,
  ImagePlus,
  Loader2,
  Package,
  Pencil,
  Printer,
  Trash2,
} from "lucide-react";
import { queryKeys } from "@/lib/query-keys";
import {
  archiveProductTemplate,
  copyProductTemplate,
  createProductTemplate,
  deleteProductTemplate,
  fetchProductCategories,
  fetchProductLabelBlob,
  fetchUoMs,
  getProductSettings,
  listTemplateImages,
  unarchiveProductTemplate,
  updateProductTemplate,
  uploadTemplateImage,
  type ProductTemplate,
  type ProductTemplateCreatePayload,
  type ProductType,
  type CostMethod,
  type ProductTracking,
} from "@/lib/products";
import { ApiError } from "@/lib/api-client";
import { fieldErrorsFrom, type FieldErrors } from "@/lib/api-errors";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Modal } from "@/components/shared/Modal";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { isRichTextEmpty, plainTextToRichText } from "@/lib/rich-text";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import {
  CheckField,
  ErpInput,
  ErpSelect,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
  RailLink,
  RailMeta,
  RailSection,
  SideRail,
  StatusPill,
  TabRow,
} from "@/components/erp";
import { ExtraPricesButton } from "./ExtraPricesButton";
import {
  SupplierEditor,
  vendorPriceErrors,
  vendorPricePayload,
  type VendorPriceDraft,
} from "./SupplierEditor";
import { resolveUploadUrl } from "@/lib/uploads";
import { INVENTORY_CRUMB, PRODUCTS_CRUMB } from "@/lib/inventory-crumbs";

type Tab = "general" | "inventory" | "purchase";

/* Odoo's own wording, so the product form and the category form that seeds it
   read the same. FIFO is absent deliberately: it needs per-layer costing this
   model does not carry. */
const COST_METHOD_LABEL: Record<CostMethod, string> = {
  standard: "Standard Price",
  average: "Average Cost (AVCO)",
};

/** A price or cost is never below zero, so the minus key does nothing. */
function blockMinus(e: React.KeyboardEvent<HTMLInputElement>) {
  if (e.key === "-") e.preventDefault();
}

function NotNegative() {
  return <span className="text-destructive">Cannot be negative.</span>;
}

export function ProductTemplateForm({
  mode,
  template,
}: {
  mode: "create" | "edit";
  template?: ProductTemplate;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const perms = useAppPermissions("products");
  const canReadCost = mode === "create" || template?.standard_price !== null;
  const templateId = template?.id;

  // Create is always editable; edit opens read-only until the user hits Edit.
  const [editing, setEditing] = useState(mode === "create");
  const [tab, setTab] = useState<Tab>("general");
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  // The server's reason a delete was refused because the product has history.
  // Shown in the same dialog, next to the one thing that works instead.
  const [deleteBlocked, setDeleteBlocked] = useState<string | null>(null);
  // Set once the operator picks a costing method by hand; after that,
  // changing category stops rewriting it under them.
  const [costMethodTouched, setCostMethodTouched] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const initialDraft = (): ProductTemplateCreatePayload => ({
    name: template?.name ?? "",
    type: template?.type ?? "consu",
    /* A new product is counted, by quantity, unless someone says otherwise
       (Nii, 2026-10-20). An existing one keeps what it was saved with. */
    is_storable: template?.is_storable ?? true,
    tracking: template?.tracking ?? "none",
    cost_method: template?.cost_method ?? "standard",
    list_price: template?.list_price ?? "1.00",
    standard_price: template?.standard_price ?? undefined,
    description: template?.description ?? null,
    uom_id: template?.uom_id ?? null,
    uom_po_id: template?.uom_po_id ?? null,
    categ_id: template?.categ_id ?? null,
    /* Off the form since NAP-218, kept in the draft so an edit does not
       silently clear a product where somebody once unticked one. Both default
       true, which is what every product has. */
    sale_ok: template?.sale_ok ?? true,
    purchase_ok: template?.purchase_ok ?? true,
    /* Owned by the Cost Estimate module (`pt_costing`), not this one — off
       by default so an existing catalogue doesn't silently become quotable
       the day that module ships. */
    use_in_quotation: template?.use_in_quotation ?? false,
    default_code: template?.default_code ?? null,
    barcode: template?.barcode ?? null,
    weight: template?.weight ?? undefined,
    volume: template?.volume ?? undefined,
    /* The Test System section is off this form (it belongs to
       `test_management`, and a species picker on a box of pipette tips is a
       question nobody in it can answer). These three stay in the draft so a
       product that already carries them keeps them through a save — dropping
       them here would quietly clear the flag on every edit. */
    is_test_system: template?.is_test_system ?? false,
    species_id: template?.species_id ?? null,
    sex: template?.sex ?? null,
  });
  const [draft, setDraft] = useState<ProductTemplateCreatePayload>(initialDraft);
  /* Vendor prices typed before the product exists. They go with the product
     on Save and the server saves both in one transaction, so a refused price
     leaves nothing half-saved and everything still typed here. */
  const [vendorDrafts, setVendorDrafts] = useState<VendorPriceDraft[]>([]);
  // Keyed `<row>.<field>`.
  const [vendorErrors, setVendorErrors] = useState<FieldErrors>({});
  const set = <K extends keyof ProductTemplateCreatePayload>(
    key: K,
    value: ProductTemplateCreatePayload[K],
  ) => setDraft((d) => ({ ...d, [key]: value }));

  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.products.categories(),
    queryFn: () => fetchProductCategories(),
  });
  const { data: uomPage } = useQuery({
    queryKey: queryKeys.products.uoms(),
    queryFn: () => fetchUoMs(),
  });
  useQuery({
    queryKey: queryKeys.products.settings(),
    queryFn: getProductSettings,
  });
  const uoms = useMemo(() => uomPage?.items ?? [], [uomPage]);

  const { data: images = [] } = useQuery({
    queryKey: ["products", "images", templateId],
    queryFn: () => listTemplateImages(templateId!),
    enabled: !!templateId,
  });

  const readOnly = !editing;
  // The minus key is blocked on both fields, but a pasted "-5" still arrives,
  // so the figure is checked too and Save waits until it is fixed.
  const priceNegative = Number(draft.list_price) < 0;
  const costNegative = canReadCost && Number(draft.standard_price) < 0;
  // A service can't hold stock, so the Inventory tab has nothing to offer it.
  const isService = draft.type === "service";

  const save = useMutation({
    mutationFn: async () => {
      /* The derived values, not the raw draft. The category and costing method
         shown on a new product are worked out from the fetched list rather than
         held in `draft`, so sending `draft` would save something other than
         what is on screen — a product on "standard" under a category that says
         Average. */
      const payload = {
        ...draft,
        categ_id: categoryId,
        cost_method: costMethod,
      };
      if (!canReadCost) delete payload.standard_price;
      if (mode === "create")
        return createProductTemplate({
          ...payload,
          suppliers: vendorDrafts.map(vendorPricePayload),
        });
      return updateProductTemplate(templateId!, payload);
    },
    onSuccess: (saved) => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["products", "templates"] });
      if (mode === "create") {
        router.push(`/products/${saved.id}`);
      } else {
        queryClient.setQueryData(queryKeys.products.template(saved.id), saved);
        setEditing(false);
      }
    },
    onError: (err) => {
      setError(err instanceof ApiError ? err.message : "Save failed.");
      // A refused vendor price: its message goes under that price's row.
      const onRows: FieldErrors = {};
      for (const [key, message] of Object.entries(fieldErrorsFrom(err))) {
        if (key.startsWith("suppliers.")) onRows[key.slice("suppliers.".length)] = message;
      }
      if (Object.keys(onRows).length > 0) {
        setVendorErrors(onRows);
        setTab("purchase");
      }
    },
  });

  const onSave = () => {
    if (mode === "create") {
      const found: FieldErrors = {};
      vendorDrafts.forEach((row, i) => {
        for (const [field, message] of Object.entries(vendorPriceErrors(row))) {
          found[`${i}.${field}`] = message;
        }
      });
      setVendorErrors(found);
      if (Object.keys(found).length > 0) {
        setTab("purchase");
        return;
      }
    }
    save.mutate();
  };

  const uploadImage = useMutation({
    mutationFn: (file: File) => uploadTemplateImage(templateId!, file),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: ["products", "images", templateId],
      }),
  });

  const onActionError = (err: unknown) =>
    setError(err instanceof ApiError ? err.message : "Action failed.");
  const invalidateList = () =>
    queryClient.invalidateQueries({ queryKey: ["products", "templates"] });

  const duplicate = useMutation({
    mutationFn: () => copyProductTemplate(templateId!),
    onSuccess: (copy) => {
      invalidateList();
      router.push(`/products/${copy.id}`);
    },
    onError: onActionError,
  });
  const archive = useMutation({
    mutationFn: () => archiveProductTemplate(templateId!),
    onSuccess: () => {
      invalidateList();
      router.push("/products");
    },
    onError: onActionError,
  });
  const unarchive = useMutation({
    mutationFn: () => unarchiveProductTemplate(templateId!),
    onSuccess: (saved) => {
      invalidateList();
      queryClient.setQueryData(queryKeys.products.template(saved.id), saved);
    },
    onError: onActionError,
  });
  const hardDelete = useMutation({
    mutationFn: () => deleteProductTemplate(templateId!),
    onSuccess: () => {
      setConfirmDelete(false);
      invalidateList();
      router.push("/products");
    },
    onError: (err) => {
      // Refused because the product has history: keep the dialog open, say
      // what holds it, and offer Archive right there rather than a dead end.
      if (err instanceof ApiError && err.code === "product_referenced") {
        setDeleteBlocked(err.message);
        return;
      }
      setConfirmDelete(false);
      onActionError(err);
    },
  });
  const closeDeleteDialog = () => {
    setConfirmDelete(false);
    setDeleteBlocked(null);
  };

  // Print — open the label/barcode PDF in a new tab. Open the tab synchronously
  // (before the await) so popup blockers don't eat it.
  const openLabel = async (kind: "label" | "barcode", format: "a4" | "ql800") => {
    if (!templateId) return;
    const win = window.open("", "_blank");
    try {
      const blob = await fetchProductLabelBlob(templateId, kind, format);
      const url = URL.createObjectURL(blob);
      if (win) win.location.href = url;
      else window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      win?.close();
      setError(
        err instanceof ApiError ? err.message : "Could not generate the label PDF.",
      );
    }
  };

  const uomName = (id?: string | null) =>
    uoms.find((u) => u.id === id)?.name ?? "";

  /* Mirrors the server's `_default_uom` (products/services.py): the seeded
     "Units", else whatever exists. Resolving it here lets the dropdowns show
     the unit that will actually be used instead of the word "(default)". */
  const defaultUomId = useMemo(
    () => uoms.find((u) => u.is_seed && u.name === "Units")?.id ?? uoms[0]?.id ?? "",
    [uoms],
  );
  const effectiveUomId = draft.uom_id ?? defaultUomId;

  /* The category the server would fall back to, identified the way
     `_default_category` identifies it — seeded, with no parent — so the two
     cannot drift apart. */
  const defaultCategory =
    categories.find((c) => c.is_seed && !c.parent_id) ?? categories[0] ?? null;

  /* What the form is actually working with. Derived rather than written back
     into `draft` by an effect: the categories arrive asynchronously, and an
     effect that syncs state to them re-renders once for no reason and gets a
     turn where the two disagree.
   *
   *  A new product shows the default instead of a placeholder naming it — the
   *  dropdown used to carry a hardcoded "(default: All)" row above the real
   *  list, which on a fresh tenant meant two identical options. An existing
   *  product keeps whatever it was saved with. */
  const categoryId =
    draft.categ_id ?? (mode === "create" ? (defaultCategory?.id ?? null) : null);

  /* Both of these are linear scans over a handful of rows. Wrapping them in
     `useMemo` bought nothing and cost the whole component its React Compiler
     optimization, because the compiler cannot prove the derived dependency
     stable. */
  const selectedCategory =
    categories.find((c) => c.id === categoryId) ?? null;

  /* Likewise the costing method: inherited from whatever category is showing,
     until the operator says otherwise. The form always sends a method, so the
     server's own inheritance never fires from here — without this a product
     created without opening the dropdown would sit on "standard" while its
     category said Average. */
  const costMethod =
    mode === "create" && !costMethodTouched && selectedCategory
      ? selectedCategory.cost_method
      : (draft.cost_method ?? "standard");

  const tabs: { key: Tab; label: string }[] = [
    { key: "general", label: "General Information" },
    /* Inventory sits second, right after General Information, because it is
       the tab the person creating a product actually has to visit: Track
       Inventory and Track By decide whether the thing can hold stock at all,
       and every batch, receipt and count downstream depends on them. Purchase
       is prices and vendors, which can wait. */
    { key: "inventory", label: "Inventory" },
    // Vendor pricelists (PROD-227). The editor was written for this tab and
    // then orphaned when the tabs were restructured — nothing has been able to
    // set a vendor price since, which quietly made replenishment (NAP-192)
    // untestable: every rule reports "no vendor". It is also where a product's
    // reorder rule is going to be set, so it stays.
    { key: "purchase", label: "Purchase" },
    /* Check In, Check Out, Sales and Accounting are gone. Every one of them
       rendered a single sentence promising a module — "More sales options
       arrive with the Sales module" — and nothing else, ever. An operator who
       opens one twice learns to distrust every other tab, so nothing is lost
       by their absence: the promise was the only content they had. */
  ];

  const isArchived = mode === "edit" && template?.active === false;

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        crumbs={[INVENTORY_CRUMB, PRODUCTS_CRUMB]}
        title={mode === "create" ? "New Product" : (template?.display_name ?? "")}
        status={
          mode === "create" ? (
            <StatusPill tone="warn">Not Saved</StatusPill>
          ) : isArchived ? (
            <StatusPill tone="neutral">Archived</StatusPill>
          ) : (
            <StatusPill tone="info">Enabled</StatusPill>
          )
        }
        actions={
          <>
          {readOnly ? (
            <>
              {templateId && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <button className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70">
                      <Printer className="size-3.5" />
                      Print
                      <ChevronDown className="size-3 text-muted-foreground" />
                    </button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="w-52">
                    <DropdownMenuItem onSelect={() => void openLabel("label", "a4")}>
                      Product Label
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      onSelect={() => void openLabel("barcode", "a4")}
                    >
                      Product Barcode
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem
                      onSelect={() => void openLabel("label", "ql800")}
                    >
                      Product Label (QL-800)
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      onSelect={() => void openLabel("barcode", "ql800")}
                    >
                      Product Barcode (QL-800)
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
              {templateId && (
                <ExtraPricesButton
                  count={template?.pricelist_item_count ?? 0}
                  templateId={templateId}
                />
              )}
              {/* Actions */}
              {templateId && (perms.canCreate || perms.canDelete) && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <button className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70">
                      Actions
                      <ChevronDown className="size-3 text-muted-foreground" />
                    </button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="w-48">
                    {perms.canCreate && (
                      <DropdownMenuItem
                        onSelect={() => duplicate.mutate()}
                        className="flex items-center gap-2"
                      >
                        <Copy className="h-4 w-4" /> Duplicate
                      </DropdownMenuItem>
                    )}
                    {perms.canDelete && (
                      <>
                        {isArchived ? (
                          <DropdownMenuItem onSelect={() => unarchive.mutate()}>
                            Unarchive
                          </DropdownMenuItem>
                        ) : (
                          <DropdownMenuItem onSelect={() => archive.mutate()}>
                            Archive
                          </DropdownMenuItem>
                        )}
                        <DropdownMenuSeparator />
                        <DropdownMenuItem
                          onSelect={() => setConfirmDelete(true)}
                          className="flex items-center gap-2 text-destructive focus:text-destructive"
                        >
                          <Trash2 className="h-4 w-4" /> Delete
                        </DropdownMenuItem>
                      </>
                    )}
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
              {perms.canUpdate && (
                <PrimaryButton onClick={() => setEditing(true)}>
                  <Pencil className="size-3.5" />
                  Edit
                </PrimaryButton>
              )}
            </>
          ) : (
            <>
              <GhostButton
                onClick={() => {
                  if (mode === "create") {
                    router.push("/products");
                  } else {
                    setDraft(initialDraft());
                    setError(null);
                    setEditing(false);
                  }
                }}
                disabled={save.isPending}
              >
                Cancel
              </GhostButton>
              <PrimaryButton
                onClick={onSave}
                disabled={
                  save.isPending || !draft.name || priceNegative || costNegative
                }
              >
                {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
                {save.isPending ? "Saving…" : "Save"}
              </PrimaryButton>
            </>
          )}
          </>
        }
      />

      <TabRow tabs={tabs} value={tab} onChange={setTab} />

      {error && (
        <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {error}
        </div>
      )}

      {/* Form on the left, the quiet rail on the right — the rail is context
          (what this thing is, who touched it), never the place work happens. */}
      <div className="flex flex-1 flex-col-reverse lg:flex-row lg:items-stretch">
        <div className="min-w-0 flex-1 bg-card">
            <div>
              {tab === "general" && (
                <>
                <FormSection>
                  <Field label="Product Name" required>
                    <ErpInput
                      value={draft.name}
                      disabled={readOnly}
                      onChange={(e) => set("name", e.target.value)}
                    />
                  </Field>
                  <Field label="Product Type">
                    <ErpSelect
                      value={draft.type}
                      disabled={readOnly}
                      onChange={(e) => {
                        const next = e.target.value as ProductType;
                        // Switching to Service clears the stock config in the
                        // same edit — the backend rejects a storable service,
                        // and that 422 would fire from a tab the user can't
                        // even see.
                        setDraft((d) => ({
                          ...d,
                          type: next,
                          ...(next === "service"
                            ? { is_storable: false, tracking: "none" as const }
                            : // Back to goods on a new product: counted again,
                              // as it started.
                              mode === "create"
                              ? { is_storable: true }
                              : {}),
                        }));
                      }}
                    >
                      <option value="consu">Consumable</option>
                      <option value="service">Service</option>
                    </ErpSelect>
                  </Field>
                  <CheckField
                    label="Use in Quotation"
                    help="Selectable as a Cost Estimate's Quotation Product (Cost Estimate module)."
                    checked={draft.use_in_quotation ?? false}
                    disabled={readOnly}
                    onChange={(v) => set("use_in_quotation", v)}
                  />
                  <Field label="Category">
                    <ErpSelect
                      value={categoryId ?? ""}
                      disabled={readOnly}
                      onChange={(e) => {
                        const id = e.target.value || null;
                        set("categ_id", id);
                        /* The category seeds the costing method at creation and
                           never afterwards — re-costing an existing product is a
                           revaluation, not a settings edit. Same rule as the
                           server (products/services.py). */
                        if (mode === "create" && !costMethodTouched) {
                          const inherited = categories.find(
                            (c) => c.id === id,
                          )?.cost_method;
                          if (inherited) set("cost_method", inherited);
                        }
                      }}
                    >
                      {/* No synthetic "(default: All)" row. Sending no
                          category makes the server fall back to the seeded
                          "All" root, so that option and the real "All" in the
                          list below it were the same choice written twice — on
                          a fresh tenant, which has exactly one category, the
                          dropdown offered two identical answers. The real row
                          is preselected instead, so what is on screen is what
                          gets saved. */}
                      {categories.length === 0 && (
                        <option value="">No categories yet</option>
                      )}
                      {/* The saved category, when the fetched list does not
                          contain it. A <select> whose value matches no option
                          silently displays the FIRST one instead, so editing
                          such a product showed some other category as though it
                          were the truth — and saving would have moved it
                          there. */}
                      {categoryId &&
                        !categories.some((c) => c.id === categoryId) && (
                          <option value={categoryId}>
                            {selectedCategory?.complete_name ??
                              selectedCategory?.name ??
                              "Current category"}
                          </option>
                        )}
                      {categories.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.complete_name ?? c.name}
                        </option>
                      ))}
                    </ErpSelect>
                  </Field>
                </FormSection>

                <FormSection heading="Pricing">
                  {/* Price & cost are the same kind (money) — grouped side by side */}
                  <Field
                    label="Sales Price"
                    help={priceNegative ? <NotNegative /> : undefined}
                  >
                    <ErpInput
                      type="number"
                      step="0.01"
                      min="0"
                      value={draft.list_price ?? ""}
                      disabled={readOnly}
                      aria-invalid={priceNegative || undefined}
                      onKeyDown={blockMinus}
                      onChange={(e) => set("list_price", e.target.value)}
                    />
                  </Field>
                  {canReadCost && (
                    <Field
                      label={`Cost (per ${uomName(effectiveUomId) || "unit"})`}
                      help={
                        costNegative ? (
                          <NotNegative />
                        ) : perms.has("update_cost") ? undefined : (
                          "Read-only — changing cost needs the cost permission."
                        )
                      }
                    >
                      <ErpInput
                        type="number"
                        step="0.01"
                        min="0"
                        value={draft.standard_price ?? ""}
                        disabled={readOnly || !perms.has("update_cost")}
                        aria-invalid={costNegative || undefined}
                        onKeyDown={blockMinus}
                        onChange={(e) => set("standard_price", e.target.value)}
                      />
                    </Field>
                  )}
                </FormSection>

                <FormSection heading="Codes">
                  <Field label="Internal Reference">
                    <ErpInput
                      value={draft.default_code ?? ""}
                      disabled={readOnly}
                      onChange={(e) => set("default_code", e.target.value || null)}
                    />
                  </Field>
                  <Field label="Barcode">
                    <ErpInput
                      value={draft.barcode ?? ""}
                      disabled={readOnly}
                      onChange={(e) => set("barcode", e.target.value || null)}
                    />
                  </Field>
                </FormSection>

                {/* "Can be sold" and "Can be purchased" are off the form
                    (NAP-218). Nothing outside this module reads either one —
                    not sales, not purchase — and the single consumer of
                    `sale_ok` is a pricelist report that has no sidebar entry,
                    so nothing can reach it. Two checkboxes everybody left
                    ticked, deciding nothing.

                    The columns stay and both default to true, so the report
                    keeps behaving and no product's meaning changes. They are
                    also still in the draft below, so an edit cannot silently
                    clear a product where somebody did once untick one. */}

                {/* The section heading is the label; a field label under it
                    read "Description" twice. */}
                <FormSection heading="Description" columns={1}>
                  <RichTextEditor
                    ariaLabel="Description"
                    value={plainTextToRichText(draft.description)}
                    readOnly={readOnly}
                    onChange={(html) =>
                      set("description", isRichTextEmpty(html) ? null : html)
                    }
                  />
                </FormSection>
                </>
              )}

              {tab === "inventory" && (
                <>
                  {/* First on the tab because everything below is counted in
                      these units. Rendered for services too: a service has no
                      stock but is still sold by the hour or the day. */}
                  <FormSection heading="Units of Measure">
                    <Field label="Unit of Measure">
                      <ErpSelect
                        value={effectiveUomId}
                        disabled={readOnly}
                        onChange={(e) => set("uom_id", e.target.value || null)}
                      >
                        {uoms.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.name}
                          </option>
                        ))}
                      </ErpSelect>
                    </Field>
                    <Field
                      label="Purchase UoM"
                      help="The unit vendors sell in, when it differs from the one you stock in."
                    >
                      <ErpSelect
                        value={draft.uom_po_id ?? effectiveUomId}
                        disabled={readOnly}
                        onChange={(e) =>
                          set("uom_po_id", e.target.value || null)
                        }
                      >
                        {uoms.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.name}
                          </option>
                        ))}
                      </ErpSelect>
                    </Field>
                  </FormSection>

                  {isService ? (
                    <div className="px-6 py-12 lg:pl-[12%] xl:pl-[16%]">
                      <p className="max-w-prose text-[13px] text-muted-foreground">
                        A service has nothing to stock, so there is no inventory
                        to track. Switch the product type to Goods on the
                        General Information tab to enable these options.
                      </p>
                    </div>
                  ) : (
                    <>
                      <FormSection heading="Stock">
                      <CheckField
                        label="Track Inventory"
                        help="Count how many of this product are on hand and where they are. Untick it for things you stock but never count — screws, tape."
                        checked={draft.is_storable ?? false}
                        disabled={readOnly}
                        onChange={(v) => set("is_storable", v)}
                      />

                      {draft.is_storable && (
                        <Field label="Track By">
                          <ErpSelect
                            value={draft.tracking ?? "none"}
                            disabled={readOnly}
                            onChange={(e) =>
                              set("tracking", e.target.value as ProductTracking)
                            }
                          >
                            <option value="none">By Quantity</option>
                            <option value="lot">By Batches</option>
                            {/* "By Unique Serial Number" is no longer offered
                                (NAP-214). Nothing this lab stocks is tracked
                                one unit at a time, and a mode that forces a
                                line per unit is an expensive mistake to make
                                by accident on a box of pipette tips.

                                Still rendered for a product that is ALREADY on
                                serial, and that is not politeness. A <select>
                                whose value matches no option displays the
                                first one instead — so dropping it outright
                                would show "By Quantity" on a serial product
                                and quietly rewrite its tracking on the next
                                save. It stays visible where it is already
                                true, and cannot be newly chosen.

                                The mode itself is untouched: the column and
                                the serial machinery in `lots.py` still work. */}
                            {draft.tracking === "serial" && (
                              <option value="serial">
                                By Unique Serial Number
                              </option>
                            )}
                          </ErpSelect>
                          {/* This used to say lots were saved but not counted.
                              They are counted now (NAP-186), so the caption
                              tells the operator what the choice will demand of
                              them instead. */}
                          {draft.tracking === "lot" && (
                            <p className="text-[13px] leading-snug text-muted-foreground">
                              Every receipt and delivery of this product will
                              ask which batch, and stock is held per batch.
                            </p>
                          )}
                          {draft.tracking === "serial" && (
                            <p className="text-[13px] leading-snug text-muted-foreground">
                              Every unit is tracked individually — one line per
                              serial number, and a serial cannot be received
                              twice while it is on hand.
                            </p>
                          )}
                        </Field>
                      )}

                      {/* How big one batch is (NAP-211).

                          Here, beside Track By, and only when By Batches is
                          chosen — it is the question that choice raises, and
                          asking it anywhere else means coming back to the
                          product after saving it.

                          One number, no name. A product tracked by batches
                          arrives one way; a list of named packs would be
                          somewhere for two answers to disagree. */}
                      {draft.is_storable && draft.tracking === "lot" && (
                        <Field
                          label="Units in one batch"
                          help="Optional. Set it and the shelf reads back as batches plus loose units — 4997 becomes “9 batches + 497”. Stock is still counted in units."
                        >
                          <ErpInput
                            type="number"
                            min="0"
                            step="any"
                            placeholder="500"
                            disabled={readOnly}
                            value={draft.units_per_batch ?? ""}
                            onChange={(e) =>
                              set(
                                "units_per_batch",
                                e.target.value === "" ? null : e.target.value,
                              )
                            }
                          />
                        </Field>
                      )}
                      </FormSection>

                      {/* NAP-139 — how the cost is maintained, not what it is.
                          The number itself stays the Cost field on the General
                          tab; this decides who gets to write it. */}
                      <FormSection heading="Valuation">
                        <Field
                          label="Costing Method"
                        >
                          <ErpSelect
                            value={costMethod}
                            disabled={readOnly}
                            onChange={(e) => {
                              setCostMethodTouched(true);
                              set("cost_method", e.target.value as CostMethod);
                            }}
                          >
                            <option value="standard">
                              {COST_METHOD_LABEL.standard}
                            </option>
                            <option value="average">
                              {COST_METHOD_LABEL.average}
                            </option>
                          </ErpSelect>
                          {/* Where the value came from. Without this the field
                              looks like a free choice, and nobody would know to
                              set it once on the category instead of on every
                              product. */}
                          {selectedCategory && (
                            <p className="text-[13px] leading-snug text-muted-foreground">
                              {selectedCategory.cost_method ===
                              costMethod ? (
                                <>
                                  Inherited from{" "}
                                  {selectedCategory.complete_name ??
                                    selectedCategory.name}
                                  .
                                </>
                              ) : (
                                <>
                                  Overrides{" "}
                                  {selectedCategory.complete_name ??
                                    selectedCategory.name}
                                  , which uses{" "}
                                  {COST_METHOD_LABEL[selectedCategory.cost_method]}
                                  .
                                </>
                              )}
                            </p>
                          )}
                        </Field>
                      </FormSection>

                      {/* On-hand lives on the Physical Inventory screen; a
                          figure here would be a second place to read stock and
                          they would disagree the moment one went stale. */}
                      <FormSection heading="On Hand" columns={1}>
                        <p className="max-w-prose text-[13px] text-muted-foreground">
                          Stock levels for this product are on{" "}
                          <Link
                            href="/inventory/physical-inventory"
                            className="text-blue-600 hover:underline dark:text-blue-400"
                          >
                            Physical Inventory
                          </Link>
                          , where they are read fresh against the shelves.
                        </p>
                      </FormSection>
                    </>
                  )}
                </>
              )}

              {tab === "purchase" && (
                <FormSection heading="Vendors" columns={1}>
                  {templateId ? (
                    <SupplierEditor
                      templateId={templateId}
                      /* Our own name and code, so the two "what does the vendor
                         call it" fields can show what they fall back to rather
                         than sitting empty and unexplained. */
                      productName={template?.name}
                      productCode={template?.default_code ?? undefined}
                    />
                  ) : (
                    <SupplierEditor
                      drafts={vendorDrafts}
                      onDraftsChange={(rows, changed) => {
                        setVendorDrafts(rows);
                        // A removed row shifts the ones after it: start clean.
                        setVendorErrors((e) => {
                          if (!changed) return {};
                          const rest = { ...e };
                          delete rest[`${changed.row}.${changed.field}`];
                          return rest;
                        });
                      }}
                      draftErrors={vendorErrors}
                      productName={draft.name || undefined}
                      productCode={draft.default_code ?? undefined}
                    />
                  )}
                </FormSection>
              )}

              {/* Comments and activity close the page, as they do on the
                  reference screens — context after the record, not beside it. */}
              {mode === "edit" && templateId && (
                <div className="border-t border-border px-6 py-8 lg:pl-[12%] xl:pl-[16%]">
                  <Chatter resModel="product.template" resId={templateId} />
                </div>
              )}
            </div>
        </div>

        {/* The rail: what this thing is, and who last touched it. */}
        {mode === "edit" && (
          <SideRail className="bg-card">
            <RailSection>
              <div className="flex flex-col gap-3">
                {images[0] ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={
                      resolveUploadUrl(images[0].url_256 ?? images[0].url) ?? ""
                    }
                    alt={template?.name ?? "Product"}
                    className="size-24 rounded-md border border-border object-cover"
                  />
                ) : (
                  <div className="flex size-24 items-center justify-center rounded-md bg-muted">
                    <Package className="size-8 text-muted-foreground/50" />
                  </div>
                )}
                {editing && perms.canUpdate && (
                  <>
                    <button
                      onClick={() => fileInput.current?.click()}
                      disabled={uploadImage.isPending}
                      className="flex items-center gap-1.5 self-start rounded-md bg-muted px-2.5 py-1.5 text-[13px] text-muted-foreground hover:text-foreground disabled:opacity-50"
                    >
                      <ImagePlus className="size-3.5" />
                      {uploadImage.isPending ? "Uploading…" : "Upload image"}
                    </button>
                    <input
                      ref={fileInput}
                      type="file"
                      accept="image/png,image/jpeg"
                      className="hidden"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) uploadImage.mutate(file);
                        e.target.value = "";
                      }}
                    />
                  </>
                )}
                <div>
                  <p className="text-sm font-medium text-foreground">
                    {template?.display_name}
                  </p>
                  {template?.default_code && (
                    <p className="text-[13px] text-muted-foreground">
                      {template.default_code}
                    </p>
                  )}
                  {!template?.default_code && template?.vendor_reference && (
                    <p className="text-[13px] italic text-muted-foreground" title="Vendor's code">
                      {template.vendor_reference}
                    </p>
                  )}
                </div>
              </div>
            </RailSection>

            <RailSection>
              <RailLink href="/inventory/physical-inventory">
                Stock on hand
              </RailLink>
              <RailLink href="/inventory/lots">Batches</RailLink>
            </RailSection>

            {template && (
              <RailSection>
                <RailMeta
                  label="Type"
                  value={template.type === "service" ? "Service" : "Goods"}
                />
                {/* No "Variants: 1". Every template has exactly one — the
                    engine makes a default variant even for a product with no
                    attributes — so the row was a constant dressed as a fact,
                    and it named a concept the UI no longer has. */}
              </RailSection>
            )}
          </SideRail>
        )}
      </div>

      <Modal
        open={confirmDelete}
        onClose={closeDeleteDialog}
        title={deleteBlocked ? "This product has history" : "Delete product"}
      >
        {deleteBlocked ? (
          <>
            <p className="text-sm text-muted-foreground">{deleteBlocked}</p>
            {isArchived && (
              <p className="mt-2 text-sm text-muted-foreground">
                It is already archived, so there is nothing more to do.
              </p>
            )}
            <div className="mt-5 flex justify-end gap-2">
              <button
                onClick={closeDeleteDialog}
                className="rounded-lg border border-border px-3 py-1.5 text-sm font-medium text-foreground hover:bg-muted/50"
              >
                {isArchived ? "Close" : "Cancel"}
              </button>
              {!isArchived && perms.canDelete && (
                <button
                  onClick={() => archive.mutate()}
                  disabled={archive.isPending}
                  className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
                >
                  {archive.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Archive instead
                </button>
              )}
            </div>
          </>
        ) : (
          <>
            <p className="text-sm text-muted-foreground">
              Permanently delete{" "}
              <span className="font-medium text-foreground">
                {template?.display_name}
              </span>
              ? This cannot be undone. A product that has been received, sent,
              ordered or invoiced keeps that history and can only be archived.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                onClick={closeDeleteDialog}
                className="rounded-lg border border-border px-3 py-1.5 text-sm font-medium text-foreground hover:bg-muted/50"
              >
                Cancel
              </button>
              <button
                onClick={() => hardDelete.mutate()}
                disabled={hardDelete.isPending}
                className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-sm font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60"
              >
                {hardDelete.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Delete
              </button>
            </div>
          </>
        )}
      </Modal>
    </div>
  );
}
