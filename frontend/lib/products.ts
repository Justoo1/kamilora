import { apiClient } from "@/lib/api-client";

// ── Types (PROD-220 — aligned with the Phase-1 catalog backend) ──────────────

export type ProductType = "consu" | "service";
/** Counting granularity for a storable product (NAP-131). `none` renders as
 *  "By Quantity"; lot/serial are stored but behave the same for now. */
export type ProductTracking = "none" | "lot" | "serial";
/** NAP-139 — how `standard_price` is maintained. FIFO is deliberately absent:
 *  it needs per-layer costing this model does not carry. */
export type CostMethod = "standard" | "average";
export type UoMType = "reference" | "bigger" | "smaller";
export type AttributeDisplayType = "radio" | "select" | "color";
export type CreateVariantMode = "always" | "dynamic" | "no_variant";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface UoMCategory {
  id: string;
  name: string;
  active: boolean;
  is_seed?: boolean;
}

export interface UoM {
  id: string;
  category_id: string;
  name: string;
  // Odoo factor semantics: 1 reference unit = factor * this unit; factor_inv
  // is the convenience inverse (how many reference units this UoM equals).
  factor: string;
  factor_inv: string;
  rounding: string;
  uom_type: UoMType;
  active: boolean;
  is_seed?: boolean;
}

/** A UoM ratio or rounding as a person writes it: 1609.34, not
 *  1609.34000000000000000000000; 1000, not 1E+3.
 *
 *  Factors and roundings cross the wire as Decimal strings at full column
 *  scale, and Python sometimes normalises them to exponent form. Unlike
 *  `formatQty` this does not round to six places — a conversion factor such
 *  as 1/3 keeps every digit a double can hold (15 significant digits also
 *  drops the float tail). Unparseable input is returned untouched. */
export function formatUomDecimal(value: string): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  return n.toLocaleString("en-US", { useGrouping: false, maximumSignificantDigits: 15 });
}

export interface ProductCategory {
  id: string;
  name: string;
  parent_id: string | null;
  complete_name: string | null;
  is_seed?: boolean;
  /** Subtree total — this category and everything beneath it. */
  product_count: number;
  /** Direct counts. These are what Delete refuses on, so the screen can grey
   *  the button for the same reason the server would give. */
  direct_product_count: number;
  child_count: number;
  /** The costing method products in this category start on. Odoo keeps this on
   *  the category (`property_cost_method`) and the product inherits it. */
  cost_method: CostMethod;
  /** Odoo's `property_valuation`. True is Automated — every validated movement
   *  posts. False is Manual: stock moves, nothing posts. */
  stock_valuation: boolean;
  stock_valuation_account_id: string | null;
  stock_input_account_id: string | null;
  stock_output_account_id: string | null;
  stock_expense_account_id: string | null;
  stock_price_difference_account_id: string | null;
  /** What this category itself says about how far ahead to warn on expiry
   *  (NAP-208). Null means it has not decided, and inherits. */
  expiry_horizon_days: number | null;
  /** What it actually resolves to once inheritance is followed: its own value,
   *  then the nearest ancestor's, then the tenant's, then 30. Computed at read
   *  time so the form can show the result of the rule, not just the rule. */
  effective_expiry_horizon_days: number;
  /** Whether this category, or anything under it, holds a product tracked by
   *  batch or serial. Only those can carry an expiry date, so this is what
   *  decides whether the expiry window is worth putting on the form. */
  has_tracked_products: boolean;
}

export interface ProductAttributeValue {
  id: string;
  name: string;
  html_color: string | null;
  is_custom: boolean;
  sequence: number;
}

export interface ProductAttribute {
  id: string;
  name: string;
  display_type: AttributeDisplayType;
  create_variant: CreateVariantMode;
  sequence: number;
  values: ProductAttributeValue[];
  is_used_on_products: boolean;
  product_tmpl_ids: string[];
}

export interface TaxSummary {
  id: string;
  name: string;
  amount: string;
}

export interface AttributeValueSummary {
  id: string;
  attribute_name: string;
  value_name: string;
}

export interface ProductTemplate {
  id: string;
  name: string;
  display_name: string;
  type: ProductType;
  list_price: string;
  lst_price: string;
  sequence: number;
  description: string | null;
  description_purchase: string | null;
  description_sale: string | null;
  uom_id: string;
  uom_po_id: string;
  categ_id: string | null;
  sale_ok: boolean;
  purchase_ok: boolean;
  active: boolean;
  currency: string;
  color: number | null;
  has_configurable_attributes: boolean;
  taxes: TaxSummary[];
  product_variant_count: number;
  // D-1 proxy fields (single-variant read-through; null otherwise).
  default_code: string | null;
  /** Only when there is no internal reference: the preferred vendor's code,
   *  labelled with the vendor ("Fisher: TIP-200"). */
  vendor_reference?: string | null;
  barcode: string | null;
  // Null when masked (caller lacks read_cost, D-13).
  standard_price: string | null;
  volume: number | null;
  weight: number | null;
  volume_uom_name: string;
  weight_uom_name: string;
  // ── Test system intake (owned by the `test_management` module) ─────────────
  // A purchasable product that IS a live animal. Species and sex are required
  // once the flag is on — they are what the colony record is created from.
  is_test_system: boolean;
  species_id: string | null;
  sex: "male" | "female" | null;
  // Owned by the `pt_costing` module — flags this product selectable as a
  // Cost Estimate's "Quotation Product".
  use_in_quotation: boolean;
  pricelist_item_count: number;
  // NAP-131 — inventory config. `is_storable` is the "Track Inventory" switch
  // and the only thing that decides whether stock is counted; `tracking` is
  // just how finely (none = "By Quantity").
  is_storable: boolean;
  tracking: ProductTracking;
  /** How many units are in one batch (NAP-211). Only meaningful
   *  alongside `tracking: "lot"`; null when nobody said. */
  units_per_batch: string | null;
  // NAP-139 — `standard` is a cost a human sets; `average` is recomputed on
  // each receipt. Either way the number itself is `standard_price`.
  cost_method: CostMethod;
  // Computed stock figures. Present in the contract now, but always 0 until
  // NAP-132 lands quants and open moves.
  qty_available: string;
  incoming_qty: string;
  outgoing_qty: string;
  virtual_available: string;
}

export interface ProductTemplateWithVariants extends ProductTemplate {
  variants: ProductVariant[];
}

export interface ProductVariant {
  id: string;
  product_tmpl_id: string;
  default_code: string | null;
  barcode: string | null;
  active: boolean;
  standard_price: string | null;
  volume: number;
  weight: number;
  attribute_values: AttributeValueSummary[];
  display_name: string;
  price_extra: string;
  lst_price: string | null;
  // D-19 concurrency stamp: max(variant.updated_at, template.updated_at).
  updated_at: string | null;
  pricelist_item_count: number;
  template: ProductTemplate | null;
}

export interface ProductPackaging {
  id: string;
  name: string;
  sequence: number;
  product_id: string | null;
  qty: string;
  barcode: string | null;
  product_uom_id: string | null;
}

export interface ProductSupplier {
  id: string;
  partner_id: string;
  product_tmpl_id: string | null;
  product_id: string | null;
  product_name: string | null;
  product_code: string | null;
  sequence: number;
  min_qty: string;
  price: string;
  currency: string;
  date_start: string | null;
  date_end: string | null;
  delay: number;
  product_uom: string | null;
  /** When it was last saved — sent back with an edit, so a save over someone
   *  else's newer one is refused rather than overwriting it. */
  updated_at: string | null;
}

export interface ProductSearchResult {
  variant_id: string | null;
  product_tmpl_id: string;
  display_name: string;
  default_code: string | null;
  /** Only when there is no internal reference (see ProductTemplate). */
  vendor_reference?: string | null;
  barcode: string | null;
  description: string | null;
  description_sale: string | null;
  description_purchase: string | null;
}

export interface PossibleCombinations {
  combinations: string[][];
  offset: number;
  limit: number;
  has_more: boolean;
}

// ── Payloads ─────────────────────────────────────────────────────────────────

export interface ProductTemplateCreatePayload {
  name: string;
  type?: ProductType;
  is_storable?: boolean;
  tracking?: ProductTracking;
  /** How many units are in one batch (NAP-211). Only meaningful
   *  alongside `tracking: "lot"`; null when nobody said. */
  units_per_batch?: string | null;
  cost_method?: CostMethod;
  list_price?: string;
  sequence?: number;
  description?: string | null;
  description_purchase?: string | null;
  description_sale?: string | null;
  uom_id?: string | null;
  uom_po_id?: string | null;
  categ_id?: string | null;
  sale_ok?: boolean;
  purchase_ok?: boolean;
  color?: number | null;
  tax_ids?: string[];
  // D-1 proxy fields — re-applied to the first variant on create.
  default_code?: string | null;
  barcode?: string | null;
  standard_price?: string;
  volume?: number;
  weight?: number;
  // Test system intake — see ProductTemplate.
  is_test_system?: boolean;
  species_id?: string | null;
  sex?: "male" | "female" | null;
  // Owned by the `pt_costing` module — see ProductTemplate.
  use_in_quotation?: boolean;
  /** Create only: vendor prices saved in the same transaction as the product. */
  suppliers?: (ProductSupplierPayload & { partner_id: string })[];
}

export type ProductTemplateUpdatePayload = Partial<ProductTemplateCreatePayload> & {
  active?: boolean;
};

export interface ProductVariantUpdatePayload {
  default_code?: string | null;
  barcode?: string | null;
  active?: boolean;
  standard_price?: string;
  volume?: number;
  weight?: number;
  // §4.3 inverse — writes list_price back through the template.
  lst_price?: string;
}

export interface AttributeLineSetPayload {
  attribute_id: string;
  value_ids: string[];
}

export interface UoMCreatePayload {
  category_id: string;
  name: string;
  factor?: string;
  factor_inv?: string;
  rounding?: string;
  uom_type?: UoMType;
}

export interface ProductCategoryCreatePayload {
  name: string;
  /** Omit for "under the default"; send null for a root of its own. The two
   *  are different requests and the server keeps them distinct. */
  parent_id?: string | null;
  cost_method?: CostMethod;
  stock_valuation?: boolean;
  stock_valuation_account_id?: string | null;
  stock_input_account_id?: string | null;
  stock_output_account_id?: string | null;
  stock_expense_account_id?: string | null;
  stock_price_difference_account_id?: string | null;
  /** Null clears it back to inheriting, which is a different request from
   *  omitting the field. */
  expiry_horizon_days?: number | null;
}

export interface ProductAttributeCreatePayload {
  name: string;
  display_type?: AttributeDisplayType;
  create_variant?: CreateVariantMode;
  sequence?: number;
}

export interface ProductAttributeValueCreatePayload {
  name: string;
  html_color?: string | null;
  is_custom?: boolean;
  sequence?: number;
}

export interface ProductPackagingPayload {
  name?: string;
  product_id?: string | null;
  qty?: string;
  barcode?: string | null;
  sequence?: number;
}

export interface ProductSupplierPayload {
  partner_id?: string;
  product_tmpl_id?: string | null;
  product_id?: string | null;
  product_name?: string | null;
  product_code?: string | null;
  sequence?: number;
  min_qty?: string;
  price?: string;
  currency?: string;
  date_start?: string | null;
  date_end?: string | null;
  delay?: number;
  /** On an edit: the `updated_at` the editor loaded. */
  expected_updated_at?: string | null;
}

// ── Product Settings (§7 — endpoint owned by foundations PROD-105b) ──────────

export interface ProductSettings {
  id: string;
  variants_enabled: boolean;
  packaging_enabled: boolean;
  pricelists_enabled: boolean;
  discount_per_line_enabled: boolean;
  /** Odoo's uom.group_uom — shows/hides the Unit of Measurement screens (NAP-156) */
  uom_enabled: boolean;
  pricelist_mode: "basic" | "advanced";
  weight_in_lbs: boolean;
  volume_in_cubic_feet: boolean;
  digits_product_price: number;
  digits_discount: number;
  digits_stock_weight: number;
  digits_volume: number;
  digits_product_uom: number;
}

export type ProductSettingsUpdate = Partial<Omit<ProductSettings, "id">>;

export function getProductSettings(): Promise<ProductSettings> {
  return apiClient.get<ProductSettings>("/products/settings/");
}

export function updateProductSettings(
  data: ProductSettingsUpdate,
): Promise<ProductSettings> {
  return apiClient.put<ProductSettings>("/products/settings/", data);
}

// ── Helpers ──────────────────────────────────────────────────────────────────

function qs(params: Record<string, unknown>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

// ── UoM ──────────────────────────────────────────────────────────────────────

export async function fetchUoMCategories(
  params: { include_archived?: boolean } = {},
): Promise<UoMCategory[]> {
  const page = await apiClient.get<Page<UoMCategory>>(
    `/products/uom-categories${qs({ size: 100, ...params })}`,
  );
  return page.items;
}

/** A category is created with its base unit — the server requires both, since
 *  no other unit can be added to a category until it has one. */
export interface UoMCategoryCreatePayload {
  name: string;
  reference_uom: { name: string; rounding?: string };
}

export function createUoMCategory(data: UoMCategoryCreatePayload): Promise<UoMCategory> {
  return apiClient.post<UoMCategory>("/products/uom-categories", data);
}

export function updateUoMCategory(
  id: string,
  data: { name?: string; active?: boolean },
): Promise<UoMCategory> {
  return apiClient.patch<UoMCategory>(`/products/uom-categories/${id}`, data);
}

export function deleteUoMCategory(id: string): Promise<void> {
  return apiClient.delete<void>(`/products/uom-categories/${id}`);
}

export interface FetchUoMsParams {
  category_id?: string;
  include_archived?: boolean;
}

export function fetchUoMs(params: FetchUoMsParams = {}): Promise<Page<UoM>> {
  return apiClient.get<Page<UoM>>(`/products/uoms${qs({ size: 100, ...params })}`);
}

export function createUoM(data: UoMCreatePayload): Promise<UoM> {
  return apiClient.post<UoM>("/products/uoms", data);
}

export function updateUoM(
  id: string,
  data: Partial<UoMCreatePayload> & { active?: boolean },
): Promise<UoM> {
  return apiClient.patch<UoM>(`/products/uoms/${id}`, data);
}

export function deleteUoM(id: string): Promise<void> {
  return apiClient.delete<void>(`/products/uoms/${id}`);
}

// ── Categories ───────────────────────────────────────────────────────────────

/** The stock accounts an Automated category would resolve to, before saving.
 *
 *  Served rather than worked out here: the mapping from "Stock Valuation" to
 *  code 1210 lives in the backend, and a second copy in the UI is the one that
 *  goes stale. Any field can come back null on a hand-built chart. */
export function fetchValuationDefaults(): Promise<
  Record<string, string | null>
> {
  return apiClient.get<Record<string, string | null>>(
    "/products/categories/valuation-defaults",
  );
}

export async function fetchProductCategories(
  includeArchived = false,
): Promise<ProductCategory[]> {
  const page = await apiClient.get<Page<ProductCategory>>(
    `/products/categories${qs({ size: 100, include_archived: includeArchived || undefined })}`,
  );
  return page.items;
}

export function createProductCategory(
  data: ProductCategoryCreatePayload,
): Promise<ProductCategory> {
  return apiClient.post<ProductCategory>("/products/categories", data);
}

export function updateProductCategory(
  id: string,
  data: Partial<ProductCategoryCreatePayload>,
): Promise<ProductCategory> {
  return apiClient.put<ProductCategory>(`/products/categories/${id}`, data);
}

export function deleteProductCategory(id: string): Promise<void> {
  return apiClient.delete<void>(`/products/categories/${id}`);
}

// ── Templates (at /products root since PROD-204b) ────────────────────────────

export interface FetchProductTemplatesParams {
  q?: string;
  type?: ProductType;
  categ_id?: string;
  sale_ok?: boolean;
  purchase_ok?: boolean;
  /** Widens the list to active AND archived — the export case. */
  include_archived?: boolean;
  /** Narrows it to the archived ones, which is what a filter labelled
   *  "Archived" means. `include_archived` merely stops hiding them, so it adds
   *  rows rather than removing them — the bug this replaces. */
  archived_only?: boolean;
  // Backend sort key (name | list_price | sequence), optional "-" prefix for desc.
  sort?: string;
  page?: number;
  size?: number;
  /** With `group_key`: only the products under one heading of the grouped
   *  list, counted by the same rule as `fetchProductTemplateGroups`. */
  group_by?: ProductGrouping;
  group_key?: string;
}

export function fetchProductTemplates(
  params: FetchProductTemplatesParams = {},
): Promise<Page<ProductTemplate>> {
  return apiClient.get<Page<ProductTemplate>>(`/products${qs({ ...params })}`);
}

/** How the product list can be grouped. */
export type ProductGrouping = "category" | "type";

/** One heading of the grouped list: a category (or type) and how many of the
 *  filtered products sit under it. `key` is what `group_key` takes to list
 *  them — a category id, "none" for uncategorized, or a product type. */
export interface ProductTemplateGroup {
  key: string;
  label: string;
  count: number;
}

/** The grouped list's headings, counted on the server under the same filters
 *  as the list. The products under each are paged separately with
 *  `fetchProductTemplates({ group_by, group_key })` — grouping never loads the
 *  catalogue. */
export function fetchProductTemplateGroups(
  params: Omit<FetchProductTemplatesParams, "sort" | "page" | "size" | "group_by" | "group_key"> & {
    by: ProductGrouping;
  },
): Promise<ProductTemplateGroup[]> {
  return apiClient.get<ProductTemplateGroup[]>(
    `/products/groups${qs({ ...params })}`,
  );
}

// ── Bulk import ──────────────────────────────────────────────────────────────

/** What the import does, or did, with one row of the file. */
export interface ProductImportRow {
  /** The row number as it appears in Excel, the heading being row 1. */
  row: number;
  /** "create", "skip" (reference already exists) or "error" (left out). */
  action: "create" | "skip" | "error";
  name: string | null;
  default_code: string | null;
  category: string | null;
  messages: string[];
  /** Set once imported. */
  product_id: string | null;
}

/** The preview, or the import's result — one shape for both. */
export interface ProductImportResult {
  /** False for a preview: nothing has been written. */
  imported: boolean;
  total_rows: number;
  to_create: number;
  to_skip: number;
  errors: number;
  /** Categories the file names that were not found — those products go into Default. */
  unknown_categories: string[];
  /** Headings the import did not recognise, and so ignored. */
  ignored_columns: string[];
  rows: ProductImportRow[];
}

/** The .xlsx to fill in, with this tenant's own categories, units and vendors. */
export function fetchProductImportTemplate(): Promise<Blob> {
  return apiClient.getBlob("/products/import/template");
}

function importForm(file: File): FormData {
  const form = new FormData();
  form.append("file", file);
  return form;
}

/** Check a file and say what importing it would do. Writes nothing. */
export function previewProductImport(file: File): Promise<ProductImportResult> {
  return apiClient.postForm<ProductImportResult>(
    "/products/import/preview",
    importForm(file),
  );
}

/** Import the file's good rows; skipped and failing rows are left out. */
export function importProducts(file: File): Promise<ProductImportResult> {
  return apiClient.postForm<ProductImportResult>(
    "/products/import",
    importForm(file),
  );
}

/** Authenticated fetch of a product label/barcode PDF (one label per active
 *  variant). kind toggles the price row; format is the A4 grid or QL-800 label. */
export function fetchProductLabelBlob(
  templateId: string,
  kind: "label" | "barcode",
  format: "a4" | "ql800",
): Promise<Blob> {
  return apiClient.getBlob(
    `/products/${templateId}/label?kind=${kind}&format=${format}`,
  );
}

export function getProductTemplate(
  id: string,
  partnerId?: string,
): Promise<ProductTemplate> {
  return apiClient.get<ProductTemplate>(
    `/products/${id}${qs({ partner_id: partnerId })}`,
  );
}

export function createProductTemplate(
  data: ProductTemplateCreatePayload,
): Promise<ProductTemplate> {
  return apiClient.post<ProductTemplate>("/products", data);
}

export function updateProductTemplate(
  id: string,
  data: ProductTemplateUpdatePayload,
): Promise<ProductTemplate> {
  return apiClient.put<ProductTemplate>(`/products/${id}`, data);
}

export function copyProductTemplate(id: string): Promise<ProductTemplate> {
  return apiClient.post<ProductTemplate>(`/products/${id}/copy`, {});
}

/** Soft-archive (Odoo active=false) — the default DELETE behaviour. */
export function archiveProductTemplate(id: string): Promise<void> {
  return apiClient.delete<void>(`/products/${id}`);
}

/** Permanent delete (?hard=true) — the API 409s if the product is referenced
 *  elsewhere, in which case the caller should archive instead. */
export function deleteProductTemplate(id: string): Promise<void> {
  return apiClient.delete<void>(`/products/${id}?hard=true`);
}

/** Restore an archived product. */
export function unarchiveProductTemplate(id: string): Promise<ProductTemplate> {
  return updateProductTemplate(id, { active: true });
}

// ── Variants (read-only) ─────────────────────────────────────────────────────
//
// Every template has at least one variant — the engine creates a default one
// even for a product with no attributes — and Sales lists them when picking a
// line. That is all the frontend does with variants now: the attribute editor,
// the combination configurator and the variant detail page were removed
// because nothing here sells the same product in several versions, and a
// half-reachable feature is worse than an absent one.

export interface FetchProductVariantsParams {
  include_archived?: boolean;
  page?: number;
  size?: number;
}

export function fetchProductVariants(
  templateId: string,
  params: FetchProductVariantsParams = {},
): Promise<Page<ProductVariant>> {
  return apiClient.get<Page<ProductVariant>>(
    `/products/${templateId}/variants${qs({ ...params })}`,
  );
}

/** A single variant by its own id (not scoped under a template) — what a
 *  caller holding only a variant id (e.g. `pt_costing`'s
 *  `quotation_product_id`/`direct_costs.product_id`) needs to resolve a
 *  display name from. */
export function fetchProductVariant(variantId: string): Promise<ProductVariant> {
  return apiClient.get<ProductVariant>(`/products/variants/${variantId}`);
}

// ── Packaging (§4.10 — API always open; the flag gates UI only) ──────────────

export function fetchPackagings(
  params: { product_id?: string; page?: number; size?: number } = {},
): Promise<Page<ProductPackaging>> {
  return apiClient.get<Page<ProductPackaging>>(
    `/products/packaging${qs({ ...params })}`,
  );
}

export function createPackaging(
  data: ProductPackagingPayload & { name: string },
): Promise<ProductPackaging> {
  return apiClient.post<ProductPackaging>("/products/packaging", data);
}

export function updatePackaging(
  id: string,
  data: ProductPackagingPayload,
): Promise<ProductPackaging> {
  return apiClient.put<ProductPackaging>(`/products/packaging/${id}`, data);
}

export function deletePackaging(id: string): Promise<void> {
  return apiClient.delete<void>(`/products/packaging/${id}`);
}

// ── Supplierinfo (§4.11) + seller selection (§5.4) ───────────────────────────

export interface FetchSuppliersParams {
  product_tmpl_id?: string;
  product_id?: string;
  partner_id?: string;
  include_archived?: boolean;
  page?: number;
  size?: number;
}

export function fetchSuppliers(
  params: FetchSuppliersParams = {},
): Promise<Page<ProductSupplier>> {
  return apiClient.get<Page<ProductSupplier>>(
    `/products/suppliers${qs({ ...params })}`,
  );
}

export function createSupplier(
  data: ProductSupplierPayload & { partner_id: string },
): Promise<ProductSupplier> {
  return apiClient.post<ProductSupplier>("/products/suppliers", data);
}

export function updateSupplier(
  id: string,
  data: ProductSupplierPayload,
): Promise<ProductSupplier> {
  return apiClient.put<ProductSupplier>(`/products/suppliers/${id}`, data);
}

export function deleteSupplier(id: string): Promise<void> {
  return apiClient.delete<void>(`/products/suppliers/${id}`);
}

export function selectSeller(
  templateId: string,
  params: {
    partner_id?: string;
    quantity?: string;
    date?: string;
    uom_id?: string;
    variant_id?: string;
  } = {},
): Promise<ProductSupplier | null> {
  return apiClient.get<ProductSupplier | null>(
    `/products/${templateId}/seller${qs({ ...params })}`,
  );
}

// ── Typeahead search (D-6a) ──────────────────────────────────────────────────

export function searchProducts(
  q: string,
  params: { partner_id?: string; include_archived?: boolean; limit?: number } = {},
): Promise<ProductSearchResult[]> {
  return apiClient.get<ProductSearchResult[]>(
    `/products/search${qs({ q, ...params })}`,
  );
}

// ── Pricelists (§4.12/§4.13, PROD-320) ───────────────────────────────────────

export type PricelistAppliedOn =
  | "3_global"
  | "2_product_category"
  | "1_product"
  | "0_product_variant";
export type PricelistComputePrice = "fixed" | "percentage" | "formula";
export type PricelistBase = "list_price" | "standard_price" | "pricelist";

export interface Pricelist {
  id: string;
  name: string;
  active: boolean;
  currency: string;
  sequence: number;
  discount_policy: "with_discount" | "without_discount";
  country_codes: string[];
  is_seed: boolean;
  item_count: number;
}

/** The Odoo display string is presentation — rebuilt client-side (§4.12). */
export function pricelistDisplayName(pricelist: Pick<Pricelist, "name" | "currency">) {
  return `${pricelist.name} (${pricelist.currency})`;
}

export interface PricelistItem {
  id: string;
  pricelist_id: string;
  applied_on: PricelistAppliedOn;
  product_tmpl_id: string | null;
  product_id: string | null;
  categ_id: string | null;
  min_quantity: string;
  date_start: string | null;
  date_end: string | null;
  compute_price: PricelistComputePrice;
  fixed_price: string | null;
  percent_price: number;
  base: PricelistBase;
  base_pricelist_id: string | null;
  price_discount: string;
  price_round: string;
  price_surcharge: string;
  price_min_margin: string;
  price_max_margin: string;
  active: boolean;
}

export type PricelistItemPayload = Partial<
  Omit<PricelistItem, "id" | "pricelist_id" | "active">
>;

export function fetchPricelists(
  params: { include_archived?: boolean; page?: number; size?: number } = {},
): Promise<Page<Pricelist>> {
  return apiClient.get<Page<Pricelist>>(`/products/pricelists${qs({ ...params })}`);
}

export function getPricelist(id: string): Promise<Pricelist> {
  return apiClient.get<Pricelist>(`/products/pricelists/${id}`);
}

export function createPricelist(data: {
  name: string;
  currency?: string;
  sequence?: number;
  discount_policy?: string;
  country_codes?: string[];
}): Promise<Pricelist> {
  return apiClient.post<Pricelist>("/products/pricelists", data);
}

export function updatePricelist(
  id: string,
  data: Partial<{
    name: string;
    active: boolean;
    currency: string;
    sequence: number;
    discount_policy: string;
    country_codes: string[];
  }>,
): Promise<Pricelist> {
  return apiClient.put<Pricelist>(`/products/pricelists/${id}`, data);
}

export function deletePricelist(id: string): Promise<void> {
  return apiClient.delete<void>(`/products/pricelists/${id}`);
}

export function fetchPricelistItems(pricelistId: string): Promise<PricelistItem[]> {
  return apiClient.get<PricelistItem[]>(`/products/pricelists/${pricelistId}/items`);
}

export function createPricelistItem(
  pricelistId: string,
  data: PricelistItemPayload,
): Promise<PricelistItem> {
  return apiClient.post<PricelistItem>(
    `/products/pricelists/${pricelistId}/items`,
    data,
  );
}

export function updatePricelistItem(
  pricelistId: string,
  itemId: string,
  data: PricelistItemPayload,
): Promise<PricelistItem> {
  return apiClient.put<PricelistItem>(
    `/products/pricelists/${pricelistId}/items/${itemId}`,
    data,
  );
}

export function deletePricelistItem(
  pricelistId: string,
  itemId: string,
): Promise<void> {
  return apiClient.delete<void>(
    `/products/pricelists/${pricelistId}/items/${itemId}`,
  );
}

// ── Pricing (D-7) + report (D-20) ─────────────────────────────────────────────

export interface PricingEntry {
  product_id: string;
  price: string;
  currency: string;
  rule_id: string | null;
}

export function fetchPricing(params: {
  product_ids: string[];
  pricelist_id?: string;
  quantity?: string;
  partner_id?: string;
  date?: string;
  uom_id?: string;
}): Promise<PricingEntry[]> {
  const search = new URLSearchParams();
  for (const id of params.product_ids) search.append("product_ids", id);
  if (params.pricelist_id) search.set("pricelist_id", params.pricelist_id);
  if (params.quantity) search.set("quantity", params.quantity);
  if (params.partner_id) search.set("partner_id", params.partner_id);
  if (params.date) search.set("date", params.date);
  if (params.uom_id) search.set("uom_id", params.uom_id);
  return apiClient.get<PricingEntry[]>(`/products/pricing?${search.toString()}`);
}

export interface PricelistReportRow {
  kind: "template" | "variant";
  product_tmpl_id: string;
  variant_id: string | null;
  name: string;
  prices: string[];
}

export interface PricelistReport {
  pricelist: { id: string; name: string; currency: string };
  columns: number[];
  rows: PricelistReportRow[];
}

export function fetchPricelistReport(params: {
  pricelist_id?: string;
  product_ids?: string[];
  quantities?: number[];
}): Promise<PricelistReport> {
  const search = new URLSearchParams();
  if (params.pricelist_id) search.set("pricelist_id", params.pricelist_id);
  for (const id of params.product_ids ?? []) search.append("product_ids", id);
  for (const qty of params.quantities ?? []) search.append("quantities", String(qty));
  const query = search.toString();
  return apiClient.get<PricelistReport>(
    `/products/pricelists/report${query ? `?${query}` : ""}`,
  );
}

// ── Images (foundations PROD-106; routes wired in PROD-221, D-11) ────────────

export interface ProductImage {
  id: string;
  owner_type: "template" | "variant";
  owner_id: string;
  url: string;
  url_1024: string | null;
  url_512: string | null;
  url_256: string | null;
  url_128: string | null;
  mime_type: string;
  sequence: number;
  is_main: boolean;
}

export function listTemplateImages(templateId: string): Promise<ProductImage[]> {
  return apiClient.get<ProductImage[]>(`/products/${templateId}/images`);
}

export function uploadTemplateImage(
  templateId: string,
  file: File,
): Promise<ProductImage> {
  const form = new FormData();
  form.append("file", file);
  return apiClient.postForm<ProductImage>(`/products/${templateId}/images`, form);
}

/** ≤1 active variant redirects the write to the template (D-11 inverse). */
export function uploadVariantImage(
  variantId: string,
  file: File,
): Promise<ProductImage> {
  const form = new FormData();
  form.append("file", file);
  return apiClient.postForm<ProductImage>(
    `/products/variants/${variantId}/images`,
    form,
  );
}

/** Variant image with template fallback (D-11). */
export function resolveVariantImage(
  variantId: string,
): Promise<ProductImage | null> {
  return apiClient.get<ProductImage | null>(`/products/variants/${variantId}/image`);
}

export function deleteProductImage(imageId: string): Promise<void> {
  return apiClient.delete<void>(`/products/images/${imageId}`);
}
