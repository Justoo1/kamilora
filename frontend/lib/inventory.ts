import { apiClient } from "@/lib/api-client";
import { toast } from "@/lib/toast";

// ── Types (NAP-130 — inventory foundations) ──────────────────────────────────

/**
 * The six Odoo location types. Only `internal` (and later `transit`) holds
 * countable stock; `view` is structure-only and the rest are the virtual
 * endpoints that make a stock move balance.
 */
export type LocationUsage =
  | "internal"
  | "view"
  | "supplier"
  | "customer"
  | "inventory"
  | "transit";

export type PickingTypeCode = "incoming" | "outgoing" | "internal";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface StockLocation {
  id: string;
  name: string;
  /** Derived path — "WH/Stock/Shelf 3". Never edited directly. */
  complete_name: string | null;
  usage: LocationUsage;
  location_id: string | null;
  company_id: string | null;
  /** Part of the warehouse skeleton — cannot be deleted. */
  is_seed: boolean;
  /** A company-shared virtual endpoint: visible to every tenant, editable by none. */
  is_shared: boolean;
}

/** Is this a place a tenant actually puts things, rather than warehouse plumbing?
 *
 *  Two kinds of row exist only to make the tree hang together, and neither can
 *  be deleted or is a shelf anyone stocks:
 *
 *  * the **shared virtuals** (Vendors, Customers, Inventory adjustment) — the
 *    counterparties that make a move balance, owned by no tenant;
 *  * the warehouse's **seeded view root** (`WH`) — a grouping node whose only
 *    job is to give `WH/Stock` its prefix.
 *
 *  Both still belong in a Parent Location picker, which is why this filters the
 *  list and not the fetch. A view location the tenant created themselves is
 *  theirs and stays visible — only the seeded root is structural. */
export function isStorageLocation(row: StockLocation): boolean {
  if (row.is_shared) return false;
  return !(row.is_seed && row.usage === "view");
}

/** Always an internal location: view and transit are seeded, never made. */
export interface StockLocationPayload {
  name: string;
  location_id?: string | null;
}

export interface StockWarehouse {
  id: string;
  name: string;
  code: string;
  is_default: boolean;
  view_location_id: string | null;
  lot_stock_id: string | null;
  wh_input_stock_loc_id: string | null;
  in_type_id: string | null;
  out_type_id: string | null;
}

export interface StockPickingType {
  id: string;
  name: string;
  code: PickingTypeCode;
  sequence: number;
  /** Middle segment of a reference: "WH/IN/00001". */
  sequence_code: string;
  /** How many references this type has issued. Editable forward only —
   *  see StockPickingTypePayload. */
  sequence_number: number;
  /** Does a transfer of this type travel in two steps (NAP-188)? */
  two_step: boolean;
  warehouse_id: string | null;
  warehouse_name: string | null;
  default_location_src_id: string | null;
  default_location_dest_id: string | null;
}

// ── Warehouse & operation type CRUD (NAP-142) ────────────────────────────────

export interface StockWarehousePayload {
  name: string;
  /** Prefixes every transfer reference, so it must be unique per company. */
  code: string;
}

export type StockWarehouseUpdate = Partial<StockWarehousePayload> & {
  is_default?: boolean;
};

export interface StockPickingTypePayload {
  name: string;
  code: PickingTypeCode;
  warehouse_id: string;
  sequence?: number;
  sequence_code?: string;
  /** Only ever moves forward — the migration case. Backward would re-issue
   *  references that already exist, so the server refuses it. */
  sequence_number?: number;
  default_location_src_id?: string | null;
  default_location_dest_id?: string | null;
}

/** One Physical Inventory row: this much of this product, at this location. */
export interface StockQuant {
  id: string;
  product_id: string;
  product_name: string;
  product_default_code: string | null;
  product_tmpl_id: string;
  location_id: string;
  location_name: string | null;
  lot_id: string | null;
  /** The batch this row is — one row per batch, so it is what tells two rows
   *  of the same product on the same shelf apart. */
  lot_name: string | null;
  lot_expiration_date: string | null;
  quantity: string;
  /** Spoken for by a confirmed delivery and not yet gone (NAP-189). */
  reserved_quantity: string;
  /** quantity - reserved. What a new delivery can actually take. */
  available_quantity: string;
  /** "9 batches + 497", or null when this product does not come in batches
   *  (NAP-211). A reading of `quantity` — units are stored, batches derived. */
  quantity_packs: string | null;
  in_date: string | null;
}

// ── Transfers: receipts (NAP-133) & deliveries (NAP-135) ─────────────────────

/** draft -> confirmed -> done, plus cancel. `confirmed` means the stock is
 *  being held for this delivery (NAP-189). */
export type PickingState =
  | "draft"
  | "confirmed"
  /** Sent but not yet arrived — two-step internal transfers only (NAP-188). */
  | "in_transit"
  | "done"
  | "cancel";

/* One set of names for all three boards and anywhere a transfer is listed,
   such as a purchase order's receipts (NAP-214). "Draft", not "To Ship": every
   other badge names a state — Ready, Done, Cancelled — and that one named an
   action, which made a promise the record had not kept: a draft has reserved
   nothing, and the next thing to do to it is confirm it, not ship it. */
export const PICKING_STATE_LABELS: Record<PickingState, string> = {
  draft: "Draft",
  confirmed: "Ready",
  in_transit: "In transit",
  done: "Done",
  cancel: "Cancelled",
};

export interface StockMoveLine {
  id: string;
  move_id: string;
  product_id: string;
  product_name: string;
  /** What actually arrived. This is the number Validate acts on. */
  qty_done: string;
  /** The same figure in batches, null when the product has no batch size. */
  qty_done_packs: string | null;
  location_id: string;
  /** Both ends are named so the Operations tab can show whichever is ours:
   *  the destination on a receipt, the source on a delivery. */
  location_name: string | null;
  location_dest_id: string;
  location_dest_name: string | null;
  lot_id: string | null;
  /** Resolved so the row reads "A-100" rather than a UUID (NAP-186). */
  lot_name: string | null;
  lot_expiration_date: string | null;
  lot_expired: boolean;
  /** How much of this line's shelf is held for it (NAP-189). Zero everywhere
   *  that does not reserve — receipts, internal transfers, drafts. */
  reserved_qty: string;
}

/** The legs a two-step transfer moves through. `undo_send` and `undo_receive`
 *  are audit records of a reversal, not work anyone does. */
export type TransitLeg = "send" | "receive" | "undo_send" | "undo_receive";

export interface StockMove {
  id: string;
  product_id: string;
  product_name: string;
  product_default_code: string | null;
  product_tmpl_id: string;
  /** Demand — what was ordered. Never changed by validation. */
  product_uom_qty: string;
  /** Derived from the move's lines. */
  quantity_done: string;
  /** What a unit is worth on this movement (NAP-140). Null on moves that
   *  predate valuation. */
  unit_cost: string | null;
  /** Demand and done, read back in batches. Separate readings because
   *  "5 batches ordered, 4 batches + 200 shipped" is what a shortfall needs
   *  to say (NAP-211). Null when the product does not come in batches. */
  demand_packs: string | null;
  done_packs: string | null;
  location_id: string;
  location_dest_id: string;
  /** What this stock was used for (NAP-213) — a study, a room, or both.
   *
   *  Neither is a location: the goods go to the Consumption virtual endpoint
   *  and these say why. The labels come down on the response so a list does not
   *  fetch a study per row. Null on the great majority of movements. */
  study_id: string | null;
  study_label: string | null;
  room_id: string | null;
  room_label: string | null;
  state: PickingState;
  /** False for products with Track Inventory off — they move but aren't counted. */
  is_tracked: boolean;
  /** none / lot / serial (NAP-186) — a serial line is held to 1, a lot is not. */
  tracking: LotTracking;
  /** Sum of the lines' holds — what this product is holding on this delivery. */
  reserved_qty: string;
  /** Which half of a two-step journey this is, or null on a one-step transfer.
   *  A two-step transfer carries a `send` and a `receive` move per product,
   *  and every undo adds a reversal move beside them. */
  transit_leg: TransitLeg | null;
  move_lines: StockMoveLine[];
}

/** One row of the Product Moves history report (NAP-171).
 *
 *  Named for the report rather than the table because `StockMove` and
 *  `StockMoveLine` above are the shapes nested inside a transfer — this is the
 *  flat, cross-transfer view of the same data with every name resolved. */
export interface ProductMove {
  id: string;
  move_id: string;
  /** The transfer's completion date once validated, otherwise when the line
   *  was recorded. The report derives it; there is no date column to read. */
  date: string | null;
  /** The transfer's reference, or why the movement happened when there is no
   *  transfer — "Adjustment", "Relocation". */
  reference: string | null;
  /** Null for adjustments and relocations: nothing to navigate to. */
  picking_id: string | null;
  picking_type_id: string | null;
  picking_type_name: string | null;
  picking_type_code: PickingTypeCode | null;
  origin_kind: "adjustment" | "relocation" | null;
  product_id: string;
  product_name: string;
  product_default_code: string | null;
  /** What actually moved — `qty_done`, not the demand. */
  quantity: string;
  location_id: string;
  location_name: string | null;
  location_dest_id: string;
  location_dest_name: string | null;
  /** Who each side actually is when it is not one of our shelves: the vendor
   *  or customer, or the study or room stock was issued to. Null on our own
   *  locations and when the transfer named nobody. */
  location_party: string | null;
  location_dest_party: string | null;
  state: PickingState;
  /** Who caused the movement (NAP-180). Null on anything not yet done, and on
   *  every row recorded before the column existed. */
  user_id: string | null;
  /** Their profile name, falling back to their email. */
  user_name: string | null;
  /** Who is ANSWERABLE for the transfer this line belongs to — a different
   *  question from who acted. Null on adjustments and relocations, which have
   *  no transfer and so nobody answerable. */
  responsible_id: string | null;
  responsible_name: string | null;
  lot_id: string | null;
}

export interface StockPickingListItem {
  id: string;
  name: string;
  origin: string | null;
  partner_id: string | null;
  partner_name: string | null;
  /** Who is answerable for the transfer — Odoo's "Responsible". */
  user_id: string | null;
  /** Their profile name, falling back to their email. */
  user_name: string | null;
  picking_type_code: "incoming" | "outgoing" | "internal";
  state: PickingState;
  scheduled_date: string | null;
  date_done: string | null;
  /** Both ends, so each board can show whichever is ours. */
  location_id: string;
  location_name: string | null;
  location_dest_id: string;
  location_dest_name: string | null;
  backorder_id: string | null;
  move_count: number;
  /** The study or room an issue is for — "NAP-8841 · Room 204" — or null.
   *  An issue has no partner, so this is who its row names instead. */
  issued_for?: string | null;
  /** The purchase order a receipt was raised from, through the link — not
   *  the free-text `origin`, which a hand-made receipt fills in. */
  purchase_order_id?: string | null;
  purchase_order_name?: string | null;
}

export interface StockPicking extends StockPickingListItem {
  picking_type_id: string;
  backorder_name: string | null;
  /** The validated transfer this one sends back (NAP-184). */
  return_of_id: string | null;
  return_of_name: string | null;
  /** References of the returns raised against this transfer. */
  returned_by: string[];
  /** Whether a return could still send anything back. When it could not and an
   *  unvalidated return holds the rest, that return. */
  returnable: boolean;
  pending_return_id: string | null;
  pending_return_name: string | null;
  /** Two-step transfers only (NAP-188). Net figures derived from the moves —
   *  sent minus un-sent — never stored. */
  two_step: boolean;
  qty_sent: string;
  qty_received: string;
  qty_in_transit: string;
  /** Who actually validated the transfer (NAP-180) — not the same as
   *  `user_id`/`user_name`, which are Responsible. Derived from the moves, so
   *  there is nothing to edit: null until validated, and null forever on a
   *  transfer that was cancelled. */
  validated_by_id: string | null;
  validated_by_name: string | null;
  /** The source document as a file, when it was given that way rather than as
   *  a reference typed into `origin`. A public URL for R2, or a path relative
   *  to the API for local disk — resolve it with `resolveUploadUrl`. */
  origin_document: string | null;
  /** The name it was uploaded under. The stored name is a UUID, and this is
   *  the only part worth showing anybody. */
  origin_document_name: string | null;
  /** The journal entry this transfer posted, if any (NAP-140). One entry per
   *  transfer, shared by all its moves. */
  account_move_id: string | null;
  account_move_name: string | null;
  moves: StockMove[];
}

export interface BackorderShortfall {
  product_id: string;
  product_name: string;
  demand: string;
  done: string;
  missing: string;
}

export interface ValidateResult {
  /** "backorder_required" means nothing was committed — ask, then re-send. */
  status: "done" | "backorder_required";
  picking: StockPicking | null;
  backorder: StockPickingListItem | null;
  shortfall: BackorderShortfall[];
}

export interface InventorySettings {
  id: string;
  /** Odoo's "Storage Locations" — reveals multi-location management. */
  storage_locations: boolean;
  /** The tenant-wide expiry warning window (NAP-208). Null means nobody has
   *  decided and the built-in 30 days applies. */
  expiry_horizon_days: number | null;
}

export type InventorySettingsUpdate = Partial<Omit<InventorySettings, "id">>;

// ── Stock valuation config (NAP-139) ─────────────────────────────────────────
// Configuration only. Nothing posts a journal entry until NAP-140.

/** One row of the tenant's chart of accounts, for the valuation pickers. */
export interface ValuationAccountOption {
  id: string;
  code: string;
  name: string;
  /** asset | liability | equity | income | expense. */
  type: string;
}

export interface CategoryValuation {
  id: string;
  name: string;
  complete_name: string | null;
  /** Off by default — a tenant that never enables it is unaffected. */
  stock_valuation: boolean;
  stock_valuation_account_id: string | null;
  stock_input_account_id: string | null;
  stock_output_account_id: string | null;
  stock_expense_account_id: string | null;
  /** NAP-141 — where a bill's price variance goes. Falls back to the seeded
   *  company-wide account when a category doesn't name its own. */
  stock_price_difference_account_id: string | null;
}

/** The account slots, in the order the screen shows them. */
export const VALUATION_ACCOUNT_FIELDS = [
  {
    key: "stock_valuation_account_id",
    label: "Stock Valuation",
    hint: "The asset account holding what's on the shelf.",
  },
  {
    key: "stock_input_account_id",
    label: "Stock Input",
    hint: "Goods received, not yet invoiced. Should drain back to zero.",
  },
  {
    key: "stock_output_account_id",
    label: "Stock Output",
    hint: "Goods delivered, not yet invoiced. Should drain back to zero.",
  },
  {
    key: "stock_expense_account_id",
    label: "Stock Expense",
    hint: "Where cost of goods sold lands, once the invoice posts.",
  },
  {
    key: "stock_price_difference_account_id",
    label: "Price Difference",
    hint: "Where a bill priced differently from the receipt's cost goes. Optional.",
  },
] as const satisfies readonly {
  key: keyof CategoryValuation;
  label: string;
  hint: string;
}[];

// ── Reconciliation report (NAP-141) ──────────────────────────────────────────

export interface ReconciliationLine {
  stock_move_id: string;
  picking_id: string;
  picking_name: string;
  /** "input" — received, not yet billed. "output" — delivered, not yet invoiced. */
  kind: "input" | "output";
  /** A return reverses a receipt or delivery: what it leaves is owed back to
   *  us, so its outstanding quantity and value are negative and net against
   *  its side. A credit note settles it, not a bill or invoice. */
  is_return: boolean;
  partner_id: string | null;
  partner_name: string | null;
  product_id: string;
  product_name: string;
  quantity_moved: string;
  quantity_settled: string;
  quantity_outstanding: string;
  unit_cost: string;
  value_outstanding: string;
  date_done: string | null;
  /** From the date the goods moved, not the document date. */
  age_days: number | null;
}

export interface ReconciliationPartner {
  partner_id: string | null;
  partner_name: string;
  input_value: string;
  output_value: string;
}

// ── Valuation report (NAP-140) ───────────────────────────────────────────────

export interface ValuationReportLine {
  product_id: string;
  product_name: string;
  category_id: string | null;
  category_name: string | null;
  quantity: string;
  unit_cost: string;
  value: string;
}

export interface ValuationReportCategory {
  category_id: string | null;
  category_name: string;
  value: string;
}

/**
 * On-hand value, and whether the ledger agrees.
 *
 * `difference` is the number worth watching: stock value and the Stock
 * Valuation account are the same figure reached two different ways, so a gap
 * means something posted that shouldn't have, or didn't that should have.
 */
export interface ValuationReport {
  lines: ValuationReportLine[];
  by_category: ValuationReportCategory[];
  total_value: string;
  account_balance: string;
  difference: string;
  /** False when valued categories post to different valuation accounts, in
   *  which case one balance isn't comparable to one total. */
  reconcilable: boolean;
  /** What the lines on screen add up to — the filtered stock value. */
  selection_value: string;
  /** The reconciliation for just the filtered categories; null unfiltered.
   *  The account side is what those products' movements posted to the Stock
   *  Valuation account. */
  selection_account_balance: string | null;
  selection_difference: string | null;
  /** Posted movements in the selection from before per-category tracking,
   *  missing from the filtered account figure. Non-zero means part of the
   *  filtered difference is history, not an error. */
  selection_unsplit_moves: number;
}

function qs(params: Record<string, unknown>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    // An array repeats the key — `?state=draft&state=confirmed`. Stringifying it
    // would send one comma-joined value, which the API rejects as an enum.
    if (Array.isArray(value)) {
      for (const item of value) {
        if (item === undefined || item === null || item === "") continue;
        search.append(key, String(item));
      }
      continue;
    }
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

// ── Locations ────────────────────────────────────────────────────────────────

/** Server caps page size at 100, and a real warehouse tree outgrows that fast —
 *  so walk every page rather than silently truncating the location list. */
const MAX_PAGE_SIZE = 100;

export async function fetchStockLocations(params?: {
  q?: string;
  usage?: LocationUsage;
  includeShared?: boolean;
}): Promise<StockLocation[]> {
  const rows: StockLocation[] = [];
  let page = 1;
  let totalPages = 1;

  do {
    const result = await apiClient.get<Page<StockLocation>>(
      `/inventory/locations${qs({
        size: MAX_PAGE_SIZE,
        page,
        q: params?.q,
        usage: params?.usage,
        include_shared: params?.includeShared,
      })}`,
    );
    rows.push(...result.items);
    totalPages = result.pages || 1;
    page += 1;
  } while (page <= totalPages);

  return rows;
}

/** One page of locations, for the Locations screen. Pickers keep
 *  `fetchStockLocations`, which walks every page: a Parent Location dropdown
 *  has to offer the whole tree. */
export function fetchStockLocationPage(params: {
  page: number;
  size: number;
  q?: string;
  usage?: LocationUsage;
  /** No shared virtuals and no seeded view root — the rows stock lives in. */
  storageOnly?: boolean;
}): Promise<Page<StockLocation>> {
  return apiClient.get<Page<StockLocation>>(
    `/inventory/locations${qs({
      page: params.page,
      size: params.size,
      q: params.q,
      usage: params.usage,
      storage_only: params.storageOnly,
    })}`,
  );
}

export function fetchStockLocation(id: string): Promise<StockLocation> {
  return apiClient.get<StockLocation>(`/inventory/locations/${id}`);
}

export function createStockLocation(
  data: StockLocationPayload,
): Promise<StockLocation> {
  return apiClient.post<StockLocation>("/inventory/locations", data);
}

export function updateStockLocation(
  id: string,
  data: Partial<StockLocationPayload>,
): Promise<StockLocation> {
  return apiClient.patch<StockLocation>(`/inventory/locations/${id}`, data);
}

export function deleteStockLocation(id: string): Promise<void> {
  return apiClient.delete<void>(`/inventory/locations/${id}`);
}

// ── Stock quants (Physical Inventory) ────────────────────────────────────────
// Read-only: levels change through receipts, deliveries and adjustments, never
// by writing a quant directly.

export async function fetchStockQuants(params?: {
  q?: string;
  locationId?: string;
  productId?: string;
}): Promise<StockQuant[]> {
  const rows: StockQuant[] = [];
  let page = 1;
  let totalPages = 1;

  do {
    const result = await apiClient.get<Page<StockQuant>>(
      `/inventory/quants${qs({
        size: MAX_PAGE_SIZE,
        page,
        q: params?.q,
        location_id: params?.locationId,
        product_id: params?.productId,
      })}`,
    );
    rows.push(...result.items);
    totalPages = result.pages || 1;
    page += 1;
  } while (page <= totalPages);

  return rows;
}

export interface StockQuantFilter {
  /** Product name, internal reference, location or batch. */
  q?: string;
  locationId?: string;
  productId?: string;
}

function quantFilterQs(params: StockQuantFilter): Record<string, unknown> {
  return {
    q: params.q,
    location_id: params.locationId,
    product_id: params.productId,
  };
}

/** One page of Physical Inventory, filtered and paged by the server. */
export function fetchStockQuantPage(
  params: StockQuantFilter & { page: number; size: number },
): Promise<Page<StockQuant>> {
  return apiClient.get<Page<StockQuant>>(
    `/inventory/quants${qs({ ...quantFilterQs(params), page: params.page, size: params.size })}`,
  );
}

export interface StockQuantSummary {
  rows: number;
  quantity: string;
  reserved_quantity: string;
  available_quantity: string;
}

/** Totals for every row the filter matches — the header, not the page. */
export function fetchStockQuantSummary(
  params: StockQuantFilter,
): Promise<StockQuantSummary> {
  return apiClient.get<StockQuantSummary>(
    `/inventory/quants/summary${qs(quantFilterQs(params))}`,
  );
}

export interface StockQuantGroup {
  key: string;
  label: string;
  quantity: string;
  reserved_quantity: string;
  available_quantity: string;
  rows: StockQuant[];
}

/** Physical Inventory by product or by location, a page of whole groups. */
export function fetchStockQuantGroups(
  params: StockQuantFilter & {
    by: "product" | "location";
    page: number;
    size: number;
  },
): Promise<Page<StockQuantGroup>> {
  return apiClient.get<Page<StockQuantGroup>>(
    `/inventory/quants/groups${qs({
      ...quantFilterQs(params),
      by: params.by,
      page: params.page,
      size: params.size,
    })}`,
  );
}

// ── Adjust & relocate (NAP-134) ──────────────────────────────────────────────

export interface QuantAdjustResult {
  /** Null when the count was zero and the row was pruned. */
  quant: StockQuant | null;
  /** Signed: positive means stock found, negative means written off. */
  delta: string;
}

export interface QuantRelocateResult {
  /** Null when the source emptied and was pruned. */
  source_quant: StockQuant | null;
  destination_quant: StockQuant | null;
  quantity: string;
}

/** Correct on-hand to what was actually counted. Takes a total, not a delta. */
export function adjustQuant(
  quantId: string,
  countedQuantity: string,
): Promise<QuantAdjustResult> {
  return apiClient.post<QuantAdjustResult>(`/inventory/quants/${quantId}/adjust`, {
    counted_quantity: countedQuantity,
  });
}

/** Count a product in at a shelf, whether or not it holds any today (NAP-182).
 *
 *  The quant-id route above can only correct a row that exists, and a row is
 *  deleted the moment on-hand reaches zero — so this is the only way to record
 *  finding stock the system believes is absent. */
export function countStockAt(input: {
  productId: string;
  locationId: string;
  countedQuantity: string;
  lotId?: string | null;
}): Promise<QuantAdjustResult> {
  return apiClient.post<QuantAdjustResult>("/inventory/quants/adjust", {
    product_id: input.productId,
    location_id: input.locationId,
    counted_quantity: input.countedQuantity,
    lot_id: input.lotId ?? null,
  });
}

/** Carry stock to another internal location. Omit quantity to move it all. */
export function relocateQuant(
  quantId: string,
  locationDestId: string,
  quantity?: string,
): Promise<QuantRelocateResult> {
  return apiClient.post<QuantRelocateResult>(
    `/inventory/quants/${quantId}/relocate`,
    { location_dest_id: locationDestId, quantity: quantity ?? null },
  );
}

// ── Transfers: receipts, deliveries & internal ────────────────────────────────
// The same document with different ends, so one client parameterised by kind.
// The kind IS the URL segment — the backend mounts one set of handlers three
// times under exactly these names.

export type LotTracking = "none" | "lot" | "serial";

export type TransferKind = "receipts" | "deliveries" | "internal-transfers";

/** What an Overview card links through to — all three are open work. */
export type TransferView = "open" | "late" | "backorders";

/** One page of a board, with every filter applied by the server — so page 2
 *  of "Late" is the second page of late transfers, not the late ones that
 *  happen to sit on page 2 of everything. */
export function fetchTransferPage(
  kind: TransferKind,
  params: {
    page: number;
    size: number;
    /** Reference, source document or partner name. */
    q?: string;
    states?: PickingState[];
    view?: TransferView;
    picking_type_id?: string;
    partner_id?: string;
  },
): Promise<Page<StockPickingListItem>> {
  return apiClient.get<Page<StockPickingListItem>>(
    `/inventory/${kind}${qs({
      page: params.page,
      size: params.size,
      q: params.q,
      state: params.states,
      view: params.view,
      picking_type_id: params.picking_type_id,
      partner_id: params.partner_id,
    })}`,
  );
}

export function fetchTransfer(
  kind: TransferKind,
  id: string,
): Promise<StockPicking> {
  return apiClient.get<StockPicking>(`/inventory/${kind}/${id}`);
}

export function createTransfer(
  kind: TransferKind,
  data: {
    origin?: string | null;
    /** A vendor on a receipt, a customer on a delivery, anyone on an internal
     *  transfer. Optional — the server rejects the wrong kind with a 422, but
     *  accepts none at all. */
    partner_id?: string | null;
    /** Who is answerable for the transfer. Omit and the server assigns whoever
     *  is creating it, which is Odoo's own default. */
    user_id?: string | null;
    scheduled_date?: string | null;
    /** On a receipt or delivery, whichever of these is ours is read and the
     *  other ignored. On an internal transfer both are read. */
    location_id?: string | null;
    location_dest_id?: string | null;
    /** Which operation type to run through. Omit for the default warehouse's. */
    picking_type_id?: string | null;
    moves: {
      product_id: string;
      product_uom_qty: string;
      /** Omit to take the product's current cost, which is the usual case. */
      unit_cost?: string | null;
      /** What this stock is for (NAP-213). Setting one sends the goods to the
       *  Consumption endpoint instead of Customers, because nobody received
       *  them and no invoice is coming. */
      study_id?: string | null;
      room_id?: string | null;
      /** What `product_uom_qty` above is counted in (NAP-211).
       *
       *  "batches" means the figure is a batch count and the server multiplies
       *  it by the product's batch size before storing. The conversion happens
       *  once, on the server; nothing on this side does the arithmetic. */
      qty_unit?: "units" | "batches";
    }[];
  },
): Promise<StockPicking> {
  return apiClient.post<StockPicking>(`/inventory/${kind}`, data);
}

/** A study stock can be issued to (NAP-213).
 *
 *  Served by inventory rather than study_radar so a warehouse operator does not
 *  need `study_radar:read` just to name what they are issuing for. */
export interface IssuableStudy {
  id: string;
  /** Null until a study is won — the picker falls back to the title. */
  study_number: string | null;
  title: string;
  state: string | null;
}

export interface IssuableRoom {
  id: string;
  name: string;
  is_active: boolean;
}

/* ── Printable reports (NAP-214) ────────────────────────────────────────────
 *
 * Same shape as the SOP reports: the server renders, the browser opens the
 * blob in a tab. `inline=true` so it previews rather than downloading — a
 * report you have to find in Downloads before you can read it is one nobody
 * prints twice. */

export function fetchValuationPdf(categoryIds?: string[]): Promise<Blob> {
  const params = new URLSearchParams({ inline: "true" });
  for (const id of categoryIds ?? []) params.append("category_id", id);
  return apiClient.getBlob(`/inventory/valuation/report/print?${params.toString()}`);
}

/** The reconciliation printout, filtered exactly as the screen is and naming
 *  the filters at the top. `kind` prints one side; both when omitted. */
export function fetchReconciliationPdf(
  params?: ReconciliationFilter & {
    kind?: ReconciliationKind;
    sort?: ReconciliationSort;
  },
): Promise<Blob> {
  return apiClient.getBlob(
    `/inventory/valuation/reconciliation/print${qs({
      inline: true,
      kind: params?.kind,
      sort: params?.sort,
      ...reconciliationFilterQs(params ?? {}),
    })}`,
  );
}

/** The Product Moves report as a PDF, filtered exactly as the screen is.
 *
 *  Takes the list's own filters — pass the same object the screen queries
 *  with — so Print prints what is on screen, every page of it, and the
 *  printout names each filter at the top. It used to be called with none. */
export function fetchProductMovesPdf(params?: {
  q?: string;
  productId?: string;
  locationId?: string;
  locationDestId?: string;
  pickingTypeId?: string;
  state?: PickingState[];
  dateFrom?: string;
  dateTo?: string;
}): Promise<Blob> {
  return apiClient.getBlob(
    `/inventory/moves/print${qs({
      inline: true,
      q: params?.q,
      product_id: params?.productId,
      location_id: params?.locationId,
      location_dest_id: params?.locationDestId,
      picking_type_id: params?.pickingTypeId,
      state: params?.state,
      date_from: params?.dateFrom,
      date_to: params?.dateTo,
    })}`,
  );
}

/** Open a rendered report in a new tab. Shared by the three Print buttons. */
export function openPdfBlob(blob: Blob): void {
  window.open(URL.createObjectURL(blob), "_blank", "noopener");
}

/** One hit from the inventory search (NAP-215).
 *
 *  `exact` marks the one the barcode scanner would have resolved to — the
 *  first pass is `scan.match_code` verbatim, so a typed code and a scanned one
 *  mean the same thing. Everything else is a candidate a person clicks. */
export interface InventorySearchHit {
  kind: "product" | "lot" | "location" | "picking";
  id: string;
  label: string;
  exact?: boolean;
  product_id?: string | null;
  product_tmpl_id?: string | null;
  product_name?: string | null;
  default_code?: string | null;
  archived?: boolean;
  expiration_date?: string | null;
  picking_type_code?: string | null;
  state?: string | null;
  origin?: string | null;
}

export function searchInventory(
  q: string,
  limit = 8,
): Promise<InventorySearchHit[]> {
  return apiClient.get<InventorySearchHit[]>(
    `/inventory/search${qs({ q, limit })}`,
  );
}

/** A quantity as a person writes it: 26, not 26.000000.
 *
 *  Every quantity crosses the wire as a string from `Numeric(18, 6)`, so it
 *  arrives with six decimal places whether or not any of them mean anything.
 *  Six screens already had their own copy of this; new code should import
 *  this one rather than add a seventh.
 *
 *  Non-numeric input is returned untouched — a figure nobody can parse is
 *  better shown as it came than silently turned into NaN. */
export function formatQty(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  // toFixed then back through Number drops the trailing zeros and the
  // floating-point tail in one step: 26.000000 → 26, 2.5 → 2.5.
  return String(Number(n.toFixed(6)));
}

/** How many units are in one batch, per product (NAP-211).
 *
 *  Asked before the transfer form offers a Units/Batches toggle — a toggle on
 *  a product with no batch size is a choice that does not exist. Products
 *  without one are simply absent from the map. */
export function fetchBatchSizes(
  productIds: string[],
): Promise<Record<string, string>> {
  if (productIds.length === 0) return Promise.resolve({});
  const params = new URLSearchParams();
  for (const id of productIds) params.append("product_id", id);
  return apiClient.get<Record<string, string>>(
    `/inventory/batch-sizes?${params.toString()}`,
  );
}

export function fetchIssuableStudies(): Promise<IssuableStudy[]> {
  return apiClient.get<IssuableStudy[]>("/inventory/studies");
}

export function fetchIssuableRooms(): Promise<IssuableRoom[]> {
  return apiClient.get<IssuableRoom[]>("/inventory/rooms");
}

export function updateTransfer(
  kind: TransferKind,
  id: string,
  data: {
    origin?: string | null;
    partner_id?: string | null;
    user_id?: string | null;
    scheduled_date?: string | null;
    location_id?: string | null;
    location_dest_id?: string | null;
  },
): Promise<StockPicking> {
  return apiClient.patch<StockPicking>(`/inventory/${kind}/${id}`, data);
}

export function deleteTransfer(kind: TransferKind, id: string): Promise<void> {
  return apiClient.delete<void>(`/inventory/${kind}/${id}`);
}

export function addTransferMove(
  kind: TransferKind,
  id: string,
  data: { product_id: string; product_uom_qty: string },
): Promise<StockPicking> {
  return apiClient.post<StockPicking>(`/inventory/${kind}/${id}/moves`, data);
}

export function deleteTransferMove(
  kind: TransferKind,
  id: string,
  moveId: string,
): Promise<StockPicking> {
  return apiClient.delete<StockPicking>(
    `/inventory/${kind}/${id}/moves/${moveId}`,
  );
}

/**
 * Change what a transfer asks for.
 *
 * Demand belongs to the move, not its lines — one product may arrive as three
 * batches, and those three lines share one demand. The server drags an
 * untouched done figure along with the correction and leaves a deliberate one
 * alone.
 */
export function updateTransferMove(
  kind: TransferKind,
  id: string,
  moveId: string,
  data: { product_uom_qty?: string },
): Promise<StockPicking> {
  return apiClient.patch<StockPicking>(
    `/inventory/${kind}/${id}/moves/${moveId}`,
    data,
  );
}

/**
 * Edit an operation line.
 *
 * Send `location_dest_id` on a receipt (where goods land) or `location_id` on a
 * delivery (which shelf they come off); the server applies whichever end is
 * genuinely ours for that direction.
 */
export function updateMoveLine(
  kind: TransferKind,
  id: string,
  lineId: string,
  data: {
    qty_done?: string;
    /** One product, one price — applied to the parent move (NAP-140). */
    unit_cost?: string;
    /** Set the batch by name, creating it if new; null clears it (NAP-186). */
    lot_name?: string | null;
    lot_id?: string | null;
    /** The date on the carton, for the batch on this line (NAP-209). Accepted
     *  on its own, so the number and the date can be typed a minute apart. */
    lot_expiration_date?: string | null;
    location_id?: string;
    location_dest_id?: string;
  },
): Promise<StockPicking> {
  return apiClient.patch<StockPicking>(
    `/inventory/${kind}/${id}/lines/${lineId}`,
    data,
  );
}

/** Abandon a transfer, keeping the document and its reference (NAP-183).
 *
 *  Refused once validated — stock has moved, so the way back is a return. */
export function cancelTransfer(
  kind: TransferKind,
  id: string,
): Promise<StockPicking> {
  return apiClient.post<StockPicking>(`/inventory/${kind}/${id}/cancel`, {});
}

/** Open a draft that sends a validated transfer's goods back (NAP-184).
 *
 *  The draft it returns runs in the OPPOSITE direction — returning a receipt
 *  gives you a delivery — so navigate by the response's own
 *  `picking_type_code`, never by the kind you asked with. */
export function returnTransfer(
  kind: TransferKind,
  id: string,
): Promise<StockPicking> {
  return apiClient.post<StockPicking>(`/inventory/${kind}/${id}/return`, {});
}

/**
 * Validate a receipt.
 *
 * Omit `createBackorder` to ask the server whether anything is short — it
 * answers `backorder_required` without committing, which is what raises the
 * prompt. Re-send with `true`/`false` to finish.
 */
export function validateTransfer(
  kind: TransferKind,
  id: string,
  createBackorder?: boolean,
): Promise<ValidateResult> {
  return apiClient.post<ValidateResult>(`/inventory/${kind}/${id}/validate`, {
    create_backorder: createBackorder ?? null,
  });
}

// ── Overview (NAP-157) ───────────────────────────────────────────────────────

export interface OperationTypeOverview {
  picking_type_id: string;
  name: string;
  code: PickingTypeCode;
  warehouse_name: string | null;
  /** Open transfers of this type — draft or confirmed. */
  process_count: number;
  /** Open and scheduled before today. */
  late_count: number;
  /** Open and created as the backorder of an earlier transfer. */
  backorder_count: number;
}

/**
 * One request for every card on the overview.
 *
 * Not `fetchTransfers` per operation type: the overview is the landing page, so
 * N requests here would be N requests on every arrival. The counts are computed
 * in one grouped query server-side.
 */
export function fetchOperationTypeOverview(): Promise<OperationTypeOverview[]> {
  return apiClient.get<OperationTypeOverview[]>("/inventory/overview");
}

// ── Warehouses & operation types ─────────────────────────────────────────────

export async function fetchWarehouses(): Promise<StockWarehouse[]> {
  const page = await apiClient.get<Page<StockWarehouse>>(
    "/inventory/warehouses?size=100",
  );
  return page.items;
}

/** Creating one also builds its locations and its two operation types. */
export function createWarehouse(
  data: StockWarehousePayload,
): Promise<StockWarehouse> {
  return apiClient.post<StockWarehouse>("/inventory/warehouses", data);
}

export function updateWarehouse(
  id: string,
  data: StockWarehouseUpdate,
): Promise<StockWarehouse> {
  return apiClient.patch<StockWarehouse>(`/inventory/warehouses/${id}`, data);
}

/** Refused while the warehouse holds stock or has transfers against it. */
export function deleteWarehouse(id: string): Promise<void> {
  return apiClient.delete<void>(`/inventory/warehouses/${id}`);
}

export async function fetchPickingTypes(): Promise<StockPickingType[]> {
  const page = await apiClient.get<Page<StockPickingType>>(
    "/inventory/picking-types?size=100",
  );
  return page.items;
}

export function createPickingType(
  data: StockPickingTypePayload,
): Promise<StockPickingType> {
  return apiClient.post<StockPickingType>("/inventory/picking-types", data);
}

export function updatePickingType(
  id: string,
  data: Partial<StockPickingTypePayload>,
): Promise<StockPickingType> {
  return apiClient.patch<StockPickingType>(`/inventory/picking-types/${id}`, data);
}

export function deletePickingType(id: string): Promise<void> {
  return apiClient.delete<void>(`/inventory/picking-types/${id}`);
}

// ── Settings ─────────────────────────────────────────────────────────────────

export function getInventorySettings(): Promise<InventorySettings> {
  return apiClient.get<InventorySettings>("/inventory/settings/");
}

export function updateInventorySettings(
  data: InventorySettingsUpdate,
): Promise<InventorySettings> {
  return apiClient.put<InventorySettings>("/inventory/settings/", data);
}

// ── Stock valuation config ───────────────────────────────────────────────────

/** The tenant's own chart of accounts — served by inventory so this screen
 *  doesn't need accounting rights to fill its dropdowns. */
/** One document holding part of a quant's reserved quantity. */
export interface ReservationHolder {
  picking_id: string;
  picking_name: string;
  picking_type_code: PickingTypeCode;
  state: PickingState;
  partner_name: string | null;
  quantity: string;
}

/** Who is holding this position, newest promise first.
 *
 *  The reserved figure on a shelf is a total with no story attached. This is
 *  the story — and the order matters: a recount trims the newest promise first,
 *  so the top of this list is what a shortfall would take from. */
export function fetchQuantReservations(
  quantId: string,
): Promise<ReservationHolder[]> {
  return apiClient.get<ReservationHolder[]>(
    `/inventory/quants/${quantId}/reservations`,
  );
}

export function fetchValuationAccounts(): Promise<ValuationAccountOption[]> {
  return apiClient.get<ValuationAccountOption[]>("/inventory/valuation/accounts");
}

export function fetchValuationReport(
  categoryIds?: string[],
): Promise<ValuationReport> {
  /* Each id brings its whole subtree server-side (NAP-214). Repeatable
     param, matching `state` on /moves. */
  const params = new URLSearchParams();
  for (const id of categoryIds ?? []) params.append("category_id", id);
  const query = params.toString();
  return apiClient.get<ValuationReport>(
    `/inventory/valuation/report${query ? `?${query}` : ""}`,
  );
}
/** What a bill (kind "input") or invoice (kind "output") for this partner
 *  could still settle. Oldest first. */
/** What a bill or invoice for this partner could settle — or, with
 *  `returns`, what their credit note could: returns sent back after billing. */
export function fetchSettleableMoves(
  partnerId: string,
  kind: "input" | "output",
  returns = false,
): Promise<ReconciliationLine[]> {
  return apiClient.get<ReconciliationLine[]>(
    `/inventory/valuation/settleable?partner_id=${partnerId}&kind=${kind}${returns ? "&returns=true" : ""}`,
  );
}

export type ReconciliationKind = "input" | "output";
export type ReconciliationSort = "age" | "value" | "partner" | "transfer";

/** The reconciliation screen's filters — one set, applied to both sides, the
 *  summary, the partners and the printout alike. */
export interface ReconciliationFilter {
  /** Transfer reference, product or partner name. */
  q?: string;
  partnerId?: string;
  /** Only lines whose transfer names no partner. */
  noPartner?: boolean;
  /** Only lines at least this many days old. */
  minAgeDays?: number;
}

function reconciliationFilterQs(f: ReconciliationFilter): Record<string, unknown> {
  return {
    q: f.q,
    partner_id: f.partnerId,
    no_partner: f.noPartner || undefined,
    min_age_days: f.minAgeDays,
  };
}

/** One side's outstanding lines, a page at a time. */
export function fetchReconciliationLines(
  params: ReconciliationFilter & {
    kind: ReconciliationKind;
    sort?: ReconciliationSort;
    page: number;
    size: number;
  },
): Promise<Page<ReconciliationLine>> {
  return apiClient.get<Page<ReconciliationLine>>(
    `/inventory/valuation/reconciliation/lines${qs({
      kind: params.kind,
      sort: params.sort,
      page: params.page,
      size: params.size,
      ...reconciliationFilterQs(params),
    })}`,
  );
}

export interface ReconciliationSummary {
  input_total: string;
  output_total: string;
  input_lines: number;
  output_lines: number;
}

/** Both sides' totals and counts under the filters — the page's header. */
export function fetchReconciliationSummary(
  params: ReconciliationFilter,
): Promise<ReconciliationSummary> {
  return apiClient.get<ReconciliationSummary>(
    `/inventory/valuation/reconciliation/summary${qs(reconciliationFilterQs(params))}`,
  );
}

export interface ReconciliationPartnerRow extends ReconciliationPartner {
  input_lines: number;
  output_lines: number;
  oldest_age_days: number | null;
}

/** Outstanding value by partner, largest balance first, a page at a time. */
export function fetchReconciliationPartners(
  params: ReconciliationFilter & { page: number; size: number },
): Promise<Page<ReconciliationPartnerRow>> {
  return apiClient.get<Page<ReconciliationPartnerRow>>(
    `/inventory/valuation/reconciliation/partners${qs({
      page: params.page,
      size: params.size,
      ...reconciliationFilterQs(params),
    })}`,
  );
}

export function fetchValuationCategories(): Promise<CategoryValuation[]> {
  return apiClient.get<CategoryValuation[]>("/inventory/valuation/categories");
}

// ── Product Moves report (NAP-171) ───────────────────────────────────────────
// One page at a time, with every filter pushed to the server. Deliberately NOT
// the walk-every-page shape the locations and quants helpers use: a movement
// history grows with how long the tenant has been trading, so fetching all of
// it to filter in the browser gets slower forever.

export function fetchProductMoves(params?: {
  q?: string;
  productId?: string;
  /** Source location. */
  locationId?: string;
  /** Destination location. */
  locationDestId?: string;
  pickingTypeId?: string;
  /** Repeatable — pass both draft and confirmed for "still open". */
  state?: PickingState[];
  /** ISO timestamps; both bounds are inclusive. */
  dateFrom?: string;
  dateTo?: string;
  page?: number;
  size?: number;
}): Promise<Page<ProductMove>> {
  return apiClient.get<Page<ProductMove>>(
    `/inventory/moves${qs({
      q: params?.q,
      product_id: params?.productId,
      location_id: params?.locationId,
      location_dest_id: params?.locationDestId,
      picking_type_id: params?.pickingTypeId,
      state: params?.state,
      date_from: params?.dateFrom,
      date_to: params?.dateTo,
      page: params?.page,
      size: params?.size,
    })}`,
  );
}

// ── Stock counts (NAP-181) ───────────────────────────────────────────────────

export type StockCountState = "draft" | "done" | "cancel";

export interface StockCountLine {
  id: string;
  product_id: string;
  product_name: string;
  product_default_code: string | null;
  lot_id: string | null;
  /** Named, not just referenced — a lot-tracked product has one count line per
   *  batch, and without this they are indistinguishable on screen. */
  lot_name: string | null;
  lot_expiration_date: string | null;
  lot_expired: boolean;
  /** What the system claimed when the line was added — a snapshot, so the
   *  discrepancy means "against what I was told", not "against now". */
  system_quantity: string;
  /** null means not counted yet, which is NOT the same as counting zero. */
  counted_quantity: string | null;
  /** counted - system. null while the line is uncounted. */
  discrepancy: string | null;
}

export interface StockCountListItem {
  id: string;
  name: string;
  location_id: string;
  location_name: string | null;
  state: StockCountState;
  user_id: string | null;
  user_name: string | null;
  applied_by_id: string | null;
  applied_by_name: string | null;
  date_done: string | null;
  line_count: number;
  uncounted_count: number;
}

export interface StockCount extends StockCountListItem {
  lines: StockCountLine[];
}

export interface StockCountApplyResult {
  count: StockCount;
  adjusted_count: number;
  skipped_count: number;
}

export function fetchStockCounts(params?: {
  state?: StockCountState;
  locationId?: string;
  page?: number;
  size?: number;
}): Promise<Page<StockCountListItem>> {
  return apiClient.get<Page<StockCountListItem>>(
    `/inventory/counts${qs({
      state: params?.state,
      location_id: params?.locationId,
      page: params?.page,
      size: params?.size,
    })}`,
  );
}

export function getStockCount(id: string): Promise<StockCount> {
  return apiClient.get<StockCount>(`/inventory/counts/${id}`);
}

export function createStockCount(input: {
  locationId: string;
  addAllProducts?: boolean;
  productIds?: string[];
}): Promise<StockCount> {
  return apiClient.post<StockCount>("/inventory/counts", {
    location_id: input.locationId,
    add_all_products: input.addAllProducts ?? true,
    product_ids: input.productIds ?? [],
  });
}

export function addStockCountLine(
  countId: string,
  productId: string,
): Promise<StockCount> {
  return apiClient.post<StockCount>(`/inventory/counts/${countId}/lines`, {
    product_id: productId,
  });
}

/** Pass null to clear the figure and un-count the line. */
export function setStockCountLine(
  countId: string,
  lineId: string,
  countedQuantity: string | null,
): Promise<StockCount> {
  return apiClient.patch<StockCount>(
    `/inventory/counts/${countId}/lines/${lineId}`,
    { counted_quantity: countedQuantity },
  );
}

export function deleteStockCountLine(
  countId: string,
  lineId: string,
): Promise<StockCount> {
  return apiClient.delete<StockCount>(
    `/inventory/counts/${countId}/lines/${lineId}`,
  );
}

export function applyStockCount(id: string): Promise<StockCountApplyResult> {
  return apiClient.post<StockCountApplyResult>(
    `/inventory/counts/${id}/apply`,
    {},
  );
}

export function cancelStockCount(id: string): Promise<StockCount> {
  return apiClient.post<StockCount>(`/inventory/counts/${id}/cancel`, {});
}

// ── Reordering rules (NAP-158) ───────────────────────────────────────────────

export interface ReorderRule {
  id: string;
  product_id: string;
  product_name: string;
  product_default_code: string | null;
  location_id: string;
  location_name: string | null;
  min_qty: string;
  max_qty: string | null;
  /** Read when the list is asked for, never stored — and it counts this
   *  location plus everything beneath it. */
  on_hand: string;
  below_minimum: boolean;
  /** What to order to clear the shortfall. Zero when the rule is met. */
  suggested_order_qty: string;
  /** Outstanding demand on open receipts heading for THIS rule's location
   *  (NAP-192). Rolls up the tree exactly as `on_hand` does: a receipt for a
   *  bay counts for the bay and for WH/Stock above it, and for nothing else. */
  inbound_qty: string;
}

export function fetchReorderRules(params?: {
  belowOnly?: boolean;
  locationId?: string;
  productId?: string;
  /** Product name or internal reference. */
  q?: string;
  page?: number;
  size?: number;
}): Promise<Page<ReorderRule>> {
  return apiClient.get<Page<ReorderRule>>(
    `/inventory/reorder-rules${qs({
      below_only: params?.belowOnly,
      location_id: params?.locationId,
      product_id: params?.productId,
      q: params?.q,
      page: params?.page,
      size: params?.size,
    })}`,
  );
}

/** How many rules match, and how many are below — for every page at once. */
export function fetchReorderRulesSummary(params?: {
  belowOnly?: boolean;
  q?: string;
}): Promise<{ rows: number; below: number }> {
  return apiClient.get<{ rows: number; below: number }>(
    `/inventory/reorder-rules/summary${qs({
      below_only: params?.belowOnly,
      q: params?.q,
    })}`,
  );
}

export function createReorderRule(input: {
  productId: string;
  locationId: string;
  minQty: string;
  maxQty?: string | null;
}): Promise<ReorderRule> {
  return apiClient.post<ReorderRule>("/inventory/reorder-rules", {
    product_id: input.productId,
    location_id: input.locationId,
    min_qty: input.minQty,
    max_qty: input.maxQty ?? null,
  });
}

/** Thresholds only — product and location are fixed once the rule exists. */
export function updateReorderRule(
  id: string,
  changes: { minQty?: string; maxQty?: string | null },
): Promise<ReorderRule> {
  const body: Record<string, string | null> = {};
  if (changes.minQty !== undefined) body.min_qty = changes.minQty;
  if (changes.maxQty !== undefined) body.max_qty = changes.maxQty;
  return apiClient.patch<ReorderRule>(`/inventory/reorder-rules/${id}`, body);
}

export function deleteReorderRule(id: string): Promise<void> {
  return apiClient.delete<void>(`/inventory/reorder-rules/${id}`);
}

// ── Lots & serials (NAP-186) ─────────────────────────────────────────────────

export interface Lot {
  id: string;
  name: string;
  product_id: string;
  product_name: string;
  product_default_code: string | null;
  tracking: LotTracking;
  expiration_date: string | null;
  ref: string | null;
  /** Read at request time across internal locations, never stored. */
  on_hand: string;
  /** A flag only — expired stock can still be moved. */
  expired: boolean;
  days_to_expiry: number | null;
  /** How many units are in one batch of this product (NAP-211). Null when
   *  nobody set a size, which is most products. */
  units_per_batch: string | null;
  /** `on_hand` read back in batches: "9 batches + 497". Computed by the server
   *  at request time, never stored — a batch count goes stale the first time
   *  somebody takes three tips out of an open box. Null when the product has
   *  no size, or when less than one full batch is left. */
  on_hand_packs: string | null;
}

export interface LotTraceabilityRow {
  id: string;
  date: string | null;
  reference: string | null;
  picking_id: string | null;
  /** Who it came from or went to — the answer to "who got this batch?". */
  partner_name: string | null;
  quantity: string;
  location_name: string | null;
  location_dest_name: string | null;
  state: PickingState | null;
  user_name: string | null;
}

export function fetchLots(params?: {
  q?: string;
  productId?: string;
  /** Only batches actually on this shelf — what a delivery's picker needs. */
  locationId?: string;
  inStockOnly?: boolean;
  /** Force one window across every batch. */
  expiringWithinDays?: number;
  /** Only batches nearing expiry, each against its own product category's
   *  horizon — the set the overview card and the digest email show. */
  expiringOnly?: boolean;
  page?: number;
  size?: number;
}): Promise<Page<Lot>> {
  return apiClient.get<Page<Lot>>(
    `/inventory/lots${qs({
      q: params?.q,
      product_id: params?.productId,
      location_id: params?.locationId,
      in_stock_only: params?.inStockOnly,
      expiring_within_days: params?.expiringWithinDays,
      expiring_only: params?.expiringOnly,
      page: params?.page,
      size: params?.size,
    })}`,
  );
}

/** How many batches the filter matches and how many of them are expired —
 *  the register's header, which speaks for every page. */
export function fetchLotsSummary(params?: {
  q?: string;
  inStockOnly?: boolean;
  expiringOnly?: boolean;
}): Promise<{ rows: number; expired: number }> {
  return apiClient.get<{ rows: number; expired: number }>(
    `/inventory/lots/summary${qs({
      q: params?.q,
      in_stock_only: params?.inStockOnly,
      expiring_only: params?.expiringOnly,
    })}`,
  );
}

/** Oldest first, unlike the rest of the module's history screens. */
export function fetchLotTraceability(
  id: string,
): Promise<LotTraceabilityRow[]> {
  return apiClient.get<LotTraceabilityRow[]>(
    `/inventory/lots/${id}/traceability`,
  );
}

export function createLot(input: {
  productId: string;
  name: string;
  expirationDate?: string | null;
  ref?: string | null;
}): Promise<Lot> {
  return apiClient.post<Lot>("/inventory/lots", {
    product_id: input.productId,
    name: input.name,
    expiration_date: input.expirationDate ?? null,
    ref: input.ref ?? null,
  });
}

/** Expiry and reference only — the number and product are fixed once set. */
export function updateLot(
  id: string,
  changes: { expirationDate?: string | null; ref?: string | null },
): Promise<Lot> {
  const body: Record<string, string | null> = {};
  if (changes.expirationDate !== undefined)
    body.expiration_date = changes.expirationDate;
  if (changes.ref !== undefined) body.ref = changes.ref;
  return apiClient.patch<Lot>(`/inventory/lots/${id}`, body);
}

export function deleteLot(id: string): Promise<void> {
  return apiClient.delete<void>(`/inventory/lots/${id}`);
}

/** Give a move another line, so one product can move as several batches.
 *
 *  `splitFromLineId` carves the new batch out of that line instead of adding
 *  on top: a receipt prefills its one line with everything ordered, so "20
 *  arrived, 8 are batch B" has to leave 12 behind rather than book 28. */
export function addTransferLine(
  kind: TransferKind,
  pickingId: string,
  moveId: string,
  input: {
    qtyDone: string;
    lotName?: string;
    lotId?: string;
    lotExpirationDate?: string;
    splitFromLineId?: string;
  },
): Promise<StockPicking> {
  return apiClient.post<StockPicking>(
    `/inventory/${kind}/${pickingId}/moves/${moveId}/lines`,
    {
      qty_done: input.qtyDone,
      lot_name: input.lotName ?? null,
      lot_id: input.lotId ?? null,
      lot_expiration_date: input.lotExpirationDate ?? null,
      split_from_line_id: input.splitFromLineId ?? null,
    },
  );
}

export function deleteTransferLine(
  kind: TransferKind,
  pickingId: string,
  lineId: string,
): Promise<StockPicking> {
  return apiClient.delete<StockPicking>(
    `/inventory/${kind}/${pickingId}/lines/${lineId}`,
  );
}

// ── Scanning (NAP-187) ───────────────────────────────────────────────────────

export type ScanKind = "product" | "lot" | "location";

export interface ScanResult {
  /** Echoed back, so an operator can see what the gun actually read. */
  code: string;
  kind: ScanKind;
  id: string;
  label: string;
  product_id: string | null;
  /** The TEMPLATE — what the product page is routed by (NAP-190). */
  product_tmpl_id: string | null;
  product_name: string | null;
  tracking: LotTracking | null;
  default_code: string | null;
  barcode: string | null;
  /** Archived products still resolve — the label is on the box. Say so. */
  archived: boolean;
  expiration_date: string | null;
  expired: boolean;
}

/** Resolve one scanned code. Exact match only, and tenant-scoped. */
export function resolveScan(code: string): Promise<ScanResult> {
  return apiClient.get<ScanResult>(
    `/inventory/scan${qs({ code })}`,
  );
}

// ── Goods in transit (NAP-188) ───────────────────────────────────────────────
/** One batch worth chasing — expiring soon, or already gone, with stock on it. */
export interface ExpiringBatchRow {
  lot_id: string;
  lot_name: string;
  product_name: string;
  expires_on: string;
  quantity: string;
  /** Negative once it has passed. Sent by the server rather than worked out
   *  here, so the card and the daily email count the same day. */
  days_left: number;
  expired: boolean;
  /** Which warning window put this row on the list (NAP-208). Shown so a batch
   *  flagged 84 days out reads as a six-month category rather than a bug. */
  horizon_days: number;
}

export interface ExpiringBatchSummary {
  total: number;
  expired: number;
  rows: ExpiringBatchRow[];
  /** Only set when the caller forced one window across every batch. With a
   *  horizon per category there is otherwise no single honest number to print. */
  forced_within_days: number | null;
}

/** Batches expiring within the window, worst first — and every already-expired
 *  one regardless of window, because those are the urgent ones.
 *
 *  Only batches with stock still on them: an expired batch with nothing left is
 *  a historical record, not a problem. */
export function fetchExpiringBatches(params?: {
  withinDays?: number;
  limit?: number;
}): Promise<ExpiringBatchSummary> {
  return apiClient.get<ExpiringBatchSummary>(
    `/inventory/lots/expiring${qs({
      within_days: params?.withinDays,
      limit: params?.limit,
    })}`,
  );
}

/** The source document, as a file rather than a typed reference.
 *
 *  PDF, JPEG or PNG up to 5 MB. The server checks the bytes with libmagic, so
 *  the extension and Content-Type the browser sends decide nothing. Uploading
 *  a second one replaces the first and deletes the old bytes. */
export function attachOriginDocument(
  kind: TransferKind,
  pickingId: string,
  file: File,
): Promise<StockPicking> {
  const form = new FormData();
  form.append("file", file);
  return apiClient.postForm<StockPicking>(
    `/inventory/${kind}/${pickingId}/origin-document`,
    form,
  );
}

export function removeOriginDocument(
  kind: TransferKind,
  pickingId: string,
): Promise<StockPicking> {
  return apiClient.delete<StockPicking>(
    `/inventory/${kind}/${pickingId}/origin-document`,
  );
}

//
// Two-step internal transfers only. A one-step type still uses validateTransfer;
// asking for send on one is a 409 that says so.

/** Leg one — the goods leave the shelf and go on the van. */
export function sendTransfer(pickingId: string): Promise<StockPicking> {
  return apiClient.post<StockPicking>(
    `/inventory/internal-transfers/${pickingId}/send`,
    {},
  );
}

/** Leg two — the goods come off the van onto the destination shelf. */
export function receiveTransfer(pickingId: string): Promise<StockPicking> {
  return apiClient.post<StockPicking>(
    `/inventory/internal-transfers/${pickingId}/receive`,
    {},
  );
}

/** Put it back on the source shelf. Refused once anything has been received. */
export function undoSendTransfer(pickingId: string): Promise<StockPicking> {
  return apiClient.post<StockPicking>(
    `/inventory/internal-transfers/${pickingId}/undo-send`,
    {},
  );
}

/** Put it back on the van. Works on a completed transfer, which is the point. */
export function undoReceiveTransfer(pickingId: string): Promise<StockPicking> {
  return apiClient.post<StockPicking>(
    `/inventory/internal-transfers/${pickingId}/undo-receive`,
    {},
  );
}


// ── Reservations (NAP-189) ───────────────────────────────────────────────────

/** One line that could not be filled from what is on the shelf.
 *
 *  Partial is an ordinary answer, not a failure: six of the ten are here, so
 *  six are held and this says what is missing so someone can chase it. */
export interface ReservationShortfall {
  product_id: string;
  product_name: string;
  wanted: string;
  reserved: string;
  short_by: string;
  location_name: string | null;
}

export interface ReservationResult {
  picking: StockPicking;
  shortfall: ReservationShortfall[];
  /** True when every line got everything it asked for. */
  fully_reserved: boolean;
}

/** Confirm — hold the stock so a second delivery cannot take it. */
export function confirmDelivery(pickingId: string): Promise<ReservationResult> {
  return apiClient.post<ReservationResult>(
    `/inventory/deliveries/${pickingId}/confirm`,
    {},
  );
}

/** Try again for whatever could not be held. Safe to press repeatedly — it
 *  releases before it takes, so it converges rather than accumulating. */
export function checkDeliveryAvailability(
  pickingId: string,
): Promise<ReservationResult> {
  return apiClient.post<ReservationResult>(
    `/inventory/deliveries/${pickingId}/check-availability`,
    {},
  );
}

/** Let the stock go without cancelling. Drops back to draft, because a
 *  confirmed delivery holding nothing would claim a promise it is not keeping. */
export function unreserveDelivery(pickingId: string): Promise<StockPicking> {
  return apiClient.post<StockPicking>(
    `/inventory/deliveries/${pickingId}/unreserve`,
    {},
  );
}


// ── Replenishment (NAP-192) ──────────────────────────────────────────────────

/** A rule that was passed over, and why. Reported rather than dropped —
 *  "nothing happened" with no reason is the failure mode of every automatic
 *  ordering screen anyone has used. */
export interface ReplenishmentSkip {
  rule_id: string;
  product_id: string;
  product_name: string;
  location_name: string | null;
  needed: string;
  already_inbound: string;
  reason: string;
}

/** An RFQ Replenish raised in Purchase (2026-10-20; draft receipts before). */
export interface ReplenishmentOrder {
  id: string;
  name: string;
  vendor_id: string;
  vendor_name: string | null;
  line_count: number;
  total_qty: string;
}

export interface ReplenishmentResult {
  orders: ReplenishmentOrder[];
  skipped: ReplenishmentSkip[];
}

/** Raise one draft RFQ per vendor, in Purchase, for everything below minimum.
 *
 *  Safe to press twice — what is already on order (open RFQs, orders and
 *  receipts) is subtracted first, so the second press finds nothing left to
 *  order. Nothing is sent and no stock moves. */
export function replenishAll(): Promise<ReplenishmentResult> {
  return apiClient.post<ReplenishmentResult>(
    "/inventory/reorder-rules/replenish",
    {},
  );
}

export function replenishRule(ruleId: string): Promise<ReplenishmentResult> {
  return apiClient.post<ReplenishmentResult>(
    `/inventory/reorder-rules/${ruleId}/replenish`,
    {},
  );
}

// ── Running low (2026-10-20) ─────────────────────────────────────────────────

/** A product a stock movement has left short: below a reordering rule's
 *  minimum, or with nothing left on any shelf. */
export interface StockAlert {
  kind: "below_minimum" | "out_of_stock";
  product_id: string;
  product_name: string;
  location_name: string | null;
  on_hand: string;
  min_qty: string | null;
}

export function fetchStockAlerts(productIds: string[]): Promise<StockAlert[]> {
  const qs = new URLSearchParams();
  for (const id of new Set(productIds)) qs.append("product_id", id);
  return apiClient.get<StockAlert[]>(`/inventory/stock-alerts?${qs.toString()}`);
}

/** How a running-low toast reads. */
export function stockAlertMessage(alert: StockAlert): string {
  if (alert.kind === "out_of_stock") return `${alert.product_name} is out of stock.`;
  return (
    `${alert.product_name} is below its minimum at ${alert.location_name ?? "its shelf"}: ` +
    `${formatQty(alert.on_hand)} on hand, minimum ${formatQty(alert.min_qty)}.`
  );
}

/** Ask, right after stock left the shelves, whether any of these products is
 *  now short, and say so in a toast with the way to the reordering rules
 *  (Nii: "a toast for the inventory when a particular stock has reached a
 *  minimum or a stock is running out"). Never gets in the way: a failed
 *  question says nothing. */
export async function announceStockAlerts(productIds: (string | null | undefined)[]) {
  const ids = productIds.filter((id): id is string => Boolean(id));
  if (ids.length === 0) return;
  let alerts: StockAlert[];
  try {
    alerts = await fetchStockAlerts(ids);
  } catch {
    return;
  }
  if (alerts.length === 0) return;
  const link = { label: "Reordering Rules", href: "/inventory/reorder-rules?below=1" };
  // The toaster holds three at a time; more than two read as one line.
  if (alerts.length > 2) {
    const names = alerts.slice(0, 2).map((a) => a.product_name).join(", ");
    toast(`${alerts.length} products are running low: ${names} and more.`, "warning", {
      link,
      duration: 10000,
    });
    return;
  }
  for (const alert of alerts) toast(stockAlertMessage(alert), "warning", { link, duration: 10000 });
}
