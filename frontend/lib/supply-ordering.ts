/**
 * Supply Ordering data layer — item requests.
 *
 * Types mirror `backend/app/api/v1/supply_ordering/schemas.py` field for
 * field, `| null` included. The `can_*` flags on every request are the
 * server's own gates, so a screen draws only the buttons that will succeed.
 */

import { apiClient } from "@/lib/api-client";
import type { Page } from "@/lib/hr";

const BASE = "/supply_ordering";

/** Build a query string, dropping empty values so the URL stays readable. */
function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) {
      for (const v of value) search.append(key, String(v));
      continue;
    }
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

// ── States ────────────────────────────────────────────────────────────────────

export type ItemRequestState =
  | "submitted"
  | "approved"
  | "on_po"
  | "ordered"
  | "to_issue"
  | "delivered"
  | "rejected";

/** Board column order — the request's path, with rejected last. Ready to
 *  Issue sits before Delivered: held in stock, waiting to be handed over,
 *  whether it came off the shelf or was bought. */
export const ITEM_REQUEST_STATES: ItemRequestState[] = [
  "submitted",
  "approved",
  "on_po",
  "ordered",
  "to_issue",
  "delivered",
  "rejected",
];

export const ITEM_REQUEST_STATE_LABELS: Record<ItemRequestState, string> = {
  submitted: "Submitted",
  approved: "Approved",
  on_po: "On Purchase Order",
  ordered: "Ordered",
  to_issue: "Ready to Issue",
  delivered: "Delivered / Closed",
  rejected: "Rejected / Closed",
};

export const ITEM_REQUEST_STATE_TONES: Record<
  ItemRequestState,
  "neutral" | "good" | "warn" | "info"
> = {
  submitted: "warn",
  approved: "info",
  on_po: "info",
  ordered: "info",
  to_issue: "good",
  delivered: "good",
  rejected: "neutral",
};

/** A quantity as people write it: 20, 2.5, 1,200 — not the API's
 *  "20.000000". The backend keeps six decimals so a 2.5 kg request survives;
 *  nobody needs to read the zeros. */
export function formatQuantity(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const n = Number(value);
  if (Number.isNaN(n)) return String(value);
  return n.toLocaleString("en-US", { maximumFractionDigits: 6 });
}

/** A decimal for an input box: "12.500000" → "12.5", "20.000000" → "20". */
export function trimDecimal(value: string | null | undefined): string {
  if (!value) return "";
  return value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
}

/** States the purchase link or the warehouse owns; the request is read-only
 *  here in them. */
export const LOCKED_STATES: ItemRequestState[] = [
  "on_po",
  "ordered",
  "to_issue",
  "delivered",
];

// ── Types ─────────────────────────────────────────────────────────────────────

export interface ItemRequest {
  id: string;
  name: string;
  state: ItemRequestState;
  state_label: string;
  requester_id: string | null;
  requester_name: string | null;
  product_id: string;
  product_name: string;
  product_code: string | null;
  quantity: string;
  unit_price: string;
  calculated_total: string;
  vendor_id: string;
  vendor_name: string | null;
  date_needed: string;
  study_id: string | null;
  study_number: string | null;
  study_title: string | null;
  auto_create_po: boolean;
  comments: string | null;
  approved_by_id: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  rejected_by_id: string | null;
  rejected_by_name: string | null;
  rejected_at: string | null;
  is_active: boolean;
  created_at: string | null;
  updated_at: string | null;
  /** The purchase link. All null until the request is on an RFQ. */
  purchase_order_line_id: string | null;
  purchase_order_id: string | null;
  purchase_order_name: string | null;
  purchase_order_state: string | null;
  qty_received: string | null;
  /** Stock first: what the shelves cover and what is bought. The issue
   *  fields stay null until Inventory holds stock for the request. */
  qty_from_stock: string;
  qty_to_order: string;
  issue_picking_id: string | null;
  issue_picking_name: string | null;
  issue_state: string | null;
  qty_held: string | null;
  qty_issued: string | null;
  /** On the detail page only, before approval: what the shelf holds now. */
  qty_in_stock: string | null;
  /** Why nobody may edit it any more; null while it is open. */
  lock_reason: string | null;
  /** Approved for what was in stock only; the rest is not bought. */
  stock_only: boolean;
  can_edit: boolean;
  can_approve: boolean;
  can_reject: boolean;
  can_archive: boolean;
  can_delete: boolean;
  /** Approved, priced, live and not yet on an order. */
  can_order: boolean;
  /** On an RFQ that is still draft or sent. */
  can_detach: boolean;
}

export interface RfqOrder {
  id: string;
  name: string | null;
  vendor_name: string | null;
  request_names: string[];
}

export interface RfqResult {
  orders: RfqOrder[];
  skipped: BulkSkipped[];
  /** Requests the shelves turned out to cover in full: nothing was bought. */
  from_stock: { id: string; name: string }[];
}

export interface OpenOrder {
  id: string;
  name: string | null;
  state: string;
  date_order: string;
  line_count: number;
  amount_total: string;
}

export interface ItemRequestCreatePayload {
  product_id: string;
  quantity: string;
  date_needed: string;
  vendor_id?: string;
  unit_price?: string;
  product_code?: string | null;
  study_id?: string | null;
  auto_create_po?: boolean;
  comments?: string | null;
}

export type ItemRequestUpdatePayload = Partial<ItemRequestCreatePayload>;

export interface Prefill {
  product_id: string;
  product_name: string;
  vendor_id: string | null;
  vendor_name: string | null;
  unit_price: string | null;
  product_code: string | null;
  currency: string | null;
  has_supplier: boolean;
}

export interface StateCounts {
  counts: Record<ItemRequestState, number>;
  total: number;
}

export interface BulkSkipped {
  id: string;
  name: string;
  reason: string;
  /** "stock_short" when an approval needs the approver's choice. */
  code?: string | null;
  held?: string | null;
  quantity?: string | null;
  product_name?: string | null;
  vendor_name?: string | null;
}

export interface BulkActionResult {
  done: number;
  skipped: BulkSkipped[];
}

export interface ItemRequestListParams {
  state?: ItemRequestState[];
  requester_id?: string;
  vendor_id?: string;
  study_id?: string;
  product_id?: string;
  q?: string;
  /** Live rows by default; false for archived only. */
  active?: boolean;
  /** Both live and archived. */
  all?: boolean;
  mine?: boolean;
  date_from?: string;
  date_to?: string;
  /** Only the requests on this purchase order (the panel on the PO page). */
  purchase_order_id?: string;
  page?: number;
  size?: number;
}

// ── API ───────────────────────────────────────────────────────────────────────

export function fetchItemRequests(
  params: ItemRequestListParams = {},
): Promise<Page<ItemRequest>> {
  return apiClient.get<Page<ItemRequest>>(`${BASE}/item-requests${qs(params)}`);
}

export function fetchItemRequestCounts(
  params: Omit<ItemRequestListParams, "state" | "page" | "size"> = {},
): Promise<StateCounts> {
  return apiClient.get<StateCounts>(`${BASE}/item-requests/summary${qs(params)}`);
}

export function fetchItemRequest(id: string): Promise<ItemRequest> {
  return apiClient.get<ItemRequest>(`${BASE}/item-requests/${id}`);
}

/** Odoo's product onchange: the cheapest supplier's vendor, price and code. */
export function fetchPrefill(params: {
  product_id: string;
  quantity?: string;
  vendor_id?: string;
}): Promise<Prefill> {
  return apiClient.get<Prefill>(`${BASE}/item-requests/prefill${qs(params)}`);
}

export function createItemRequest(data: ItemRequestCreatePayload): Promise<ItemRequest> {
  return apiClient.post<ItemRequest>(`${BASE}/item-requests`, data);
}

export function updateItemRequest(
  id: string,
  data: ItemRequestUpdatePayload,
): Promise<ItemRequest> {
  return apiClient.patch<ItemRequest>(`${BASE}/item-requests/${id}`, data);
}

export function deleteItemRequest(id: string): Promise<void> {
  return apiClient.delete<void>(`${BASE}/item-requests/${id}`);
}

/** What the approver chose when the shelf was short: issue what is there and
 *  order the rest, or issue only what is there. */
export type ApproveRest = "order" | "stock_only";

/** Approve. Without `rest`, a request the shelf cannot cover is refused with
 *  code "stock_short" and the figures in `details` (see StockShortDialog). */
export function approveItemRequest(id: string, rest?: ApproveRest): Promise<ItemRequest> {
  return apiClient.post<ItemRequest>(`${BASE}/item-requests/${id}/approve`, rest ? { rest } : {});
}

/** The figures a "stock_short" refusal carries. */
export interface StockShort {
  name: string;
  held: string;
  quantity: string;
  can_order?: boolean;
  /** What and from whom, so the dialog can say what each choice does. */
  product_name?: string | null;
  vendor_name?: string | null;
}

export function rejectItemRequest(id: string, reason?: string): Promise<ItemRequest> {
  return apiClient.post<ItemRequest>(`${BASE}/item-requests/${id}/reject`, {
    reason: reason || null,
  });
}

export function archiveItemRequest(id: string): Promise<ItemRequest> {
  return apiClient.post<ItemRequest>(`${BASE}/item-requests/${id}/archive`, {});
}

export function unarchiveItemRequest(id: string): Promise<ItemRequest> {
  return apiClient.post<ItemRequest>(`${BASE}/item-requests/${id}/unarchive`, {});
}

// ── Study expenses ────────────────────────────────────────────────────────────

/** One study's money through its requests. Only `ordered` is spend; `committed`
 *  is on an RFQ, `requested` not yet on any order, `invoiced` posted vendor
 *  bills, `variance` ordered minus invoiced, `from_stock` taken off the shelf
 *  instead of bought. */
export interface StudyExpenseSummary {
  study_id: string;
  study_number: string | null;
  study_title: string;
  study_state: string | null;
  request_count: number;
  requested: string;
  committed: string;
  ordered: string;
  invoiced: string;
  variance: string;
  from_stock: string;
}

export interface StudyExpenseCategory {
  category: string;
  request_count: number;
  requested: string;
  committed: string;
  ordered: string;
  invoiced: string;
  variance: string;
  from_stock: string;
}

export interface StudyExpenseLine {
  request_id: string;
  name: string;
  state: ItemRequestState;
  state_label: string;
  product_name: string;
  category: string;
  quantity: string;
  unit_price: string;
  amount: string;
  from_stock: string;
  purchase_order_id: string | null;
  purchase_order_name: string | null;
  purchase_order_state: string | null;
  invoiced: string;
  requester_name: string | null;
  date_needed: string;
}

export interface StudyExpenseDetail extends StudyExpenseSummary {
  by_category: StudyExpenseCategory[];
  lines: StudyExpenseLine[];
}

export function fetchStudyExpenses(
  params: { q?: string; page?: number; size?: number } = {},
): Promise<Page<StudyExpenseSummary>> {
  return apiClient.get<Page<StudyExpenseSummary>>(`${BASE}/study-expenses${qs(params)}`);
}

export function fetchStudyExpenseDetail(studyId: string): Promise<StudyExpenseDetail> {
  return apiClient.get<StudyExpenseDetail>(`${BASE}/study-expenses/${studyId}`);
}

// ── The form's lookups (served by this module under its own read right) ───────

export interface ProductLookupHit {
  variant_id: string | null;
  product_tmpl_id: string;
  display_name: string;
  default_code: string | null;
  barcode: string | null;
}

export interface VendorOption {
  id: string;
  name: string;
}

export interface StudyOption {
  id: string;
  study_number: string | null;
  title: string;
}

export function lookupProducts(q: string, limit = 20): Promise<ProductLookupHit[]> {
  return apiClient.get<ProductLookupHit[]>(`${BASE}/lookups/products${qs({ q, limit })}`);
}

export function lookupVendors(q: string, limit = 20): Promise<VendorOption[]> {
  return apiClient.get<VendorOption[]>(`${BASE}/lookups/vendors${qs({ q, limit })}`);
}

export function lookupStudies(q: string, limit = 20): Promise<StudyOption[]> {
  return apiClient.get<StudyOption[]>(`${BASE}/lookups/studies${qs({ q, limit })}`);
}

// ── Animal orders ─────────────────────────────────────────────────────────────

/** Odoo's seven animal-order statuses. Read from the item request behind the
 *  order on every request, never stored. */
export type AnimalOrderState =
  | "submitted"
  | "pending_approval"
  | "approved"
  | "on_rfq"
  | "ordered"
  | "delivered"
  | "rejected";

export const ANIMAL_ORDER_STATE_TONES: Record<AnimalOrderState, "neutral" | "good" | "warn" | "info"> = {
  submitted: "warn",
  pending_approval: "warn",
  approved: "info",
  on_rfq: "info",
  ordered: "info",
  delivered: "good",
  rejected: "neutral",
};

/** Odoo's `study.animal_order`: the study director's part, the Animal
 *  Orderer's part, and what the item request behind it says. */
export interface AnimalOrder {
  id: string;
  study_id: string;
  study_number: string | null;
  study_title: string | null;
  is_glp: boolean;
  study_director_id: string | null;
  study_director_name: string | null;
  species_id: string;
  species_label: string | null;
  strain_id: string;
  strain_label: string | null;
  male_count: number;
  female_count: number;
  male_characteristics: string[];
  female_characteristics: string[];
  duration_id: string | null;
  duration_label: string | null;
  date_needed: string;
  date_release: string | null;
  date_study_start: string | null;
  request_number: string | null;
  room_id: string | null;
  room_name: string | null;
  date_scheduled_arrival: string | null;
  item_request_id: string | null;
  item_request_name: string | null;
  vendor_name: string | null;
  purchase_order_name: string | null;
  animal_orderer_name: string | null;
  item_request_created_at: string | null;
  created_by_name: string | null;
  created_at: string | null;
  state: AnimalOrderState;
  status_label: string;
  can_edit: boolean;
  can_edit_orderer: boolean;
  can_raise_request: boolean;
  can_delete: boolean;
}

export interface AnimalOrderPayload {
  study_id: string;
  study_director_id: string;
  species_id: string;
  strain_id: string;
  male_count: number;
  female_count: number;
  male_characteristics: string[];
  female_characteristics: string[];
  duration_id: string | null;
  date_needed: string;
  date_release: string | null;
  date_study_start: string | null;
  /** The Animal Orderer's part: only someone holding `animal_order` sends it. */
  request_number?: string | null;
  room_id?: string | null;
  date_scheduled_arrival?: string | null;
}

export type AnimalOrderUpdatePayload = Partial<Omit<AnimalOrderPayload, "study_id">>;

export interface AnimalOrderListParams {
  q?: string;
  /** One or more of the seven statuses — the board asks per column. */
  state?: string[];
  page?: number;
  size?: number;
}

export function fetchAnimalOrders(params: AnimalOrderListParams = {}): Promise<Page<AnimalOrder>> {
  return apiClient.get<Page<AnimalOrder>>(`${BASE}/animal-orders${qs(params)}`);
}

export interface AnimalOrderColumn {
  state: AnimalOrderState;
  label: string;
  count: number;
}

export interface AnimalOrderCounts {
  /** Odoo's seven statuses in its kanban order, empty ones included. */
  columns: AnimalOrderColumn[];
  total: number;
}

export function fetchAnimalOrderCounts(params: { q?: string } = {}): Promise<AnimalOrderCounts> {
  return apiClient.get<AnimalOrderCounts>(`${BASE}/animal-orders/summary${qs(params)}`);
}

export function fetchAnimalOrder(id: string): Promise<AnimalOrder> {
  return apiClient.get<AnimalOrder>(`${BASE}/animal-orders/${id}`);
}

export function createAnimalOrder(payload: AnimalOrderPayload): Promise<AnimalOrder> {
  return apiClient.post<AnimalOrder>(`${BASE}/animal-orders`, payload);
}

export function updateAnimalOrder(id: string, payload: AnimalOrderUpdatePayload): Promise<AnimalOrder> {
  return apiClient.patch<AnimalOrder>(`${BASE}/animal-orders/${id}`, payload);
}

export function deleteAnimalOrder(id: string): Promise<void> {
  return apiClient.delete<void>(`${BASE}/animal-orders/${id}`);
}

export interface AnimalOrderRequestPayload {
  product_id: string;
  vendor_id?: string | null;
  unit_price?: string | null;
}

/** The Animal Orderer raises the item request behind the order. */
export function raiseAnimalOrderRequest(id: string, payload: AnimalOrderRequestPayload): Promise<AnimalOrder> {
  return apiClient.post<AnimalOrder>(`${BASE}/animal-orders/${id}/item-request`, payload);
}

export interface ProductSuggestion {
  product_id: string;
  display_name: string;
}

export function fetchProductSuggestion(id: string): Promise<ProductSuggestion | null> {
  return apiClient.get<ProductSuggestion | null>(`${BASE}/animal-orders/${id}/product-suggestion`);
}

/** Odoo's "Animal Request" form. Fetched as a blob with the bearer token;
 *  no `.pdf` in the path (download managers seize those). */
export function fetchAnimalRequestPdf(id: string): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/animal-orders/${id}/pdf?inline=true`);
}

export function lookupCharacteristics(q: string): Promise<string[]> {
  return apiClient.get<string[]>(`${BASE}/animal-orders/characteristics${qs({ q })}`);
}

export interface RefOption {
  id: string;
  label: string;
}

export function lookupSpecies(q: string): Promise<RefOption[]> {
  return apiClient.get<RefOption[]>(`${BASE}/lookups/species${qs({ q })}`);
}

export function lookupStrains(speciesId: string | null, q: string): Promise<RefOption[]> {
  return apiClient.get<RefOption[]>(
    `${BASE}/lookups/strains${qs({ species_id: speciesId ?? undefined, q })}`,
  );
}

/** The plus beside an animal order's strain: adds one to Projects' list
 *  (it has no screen for strains). The same name again returns the same one. */
export function addStrain(speciesId: string, label: string): Promise<RefOption> {
  return apiClient.post<RefOption>(`${BASE}/lookups/strains`, { species_id: speciesId, label });
}

export function lookupDurations(q: string): Promise<RefOption[]> {
  return apiClient.get<RefOption[]>(`${BASE}/lookups/durations${qs({ q })}`);
}

export function lookupRooms(q: string): Promise<RefOption[]> {
  return apiClient.get<RefOption[]>(`${BASE}/lookups/rooms${qs({ q })}`);
}

export function lookupPeople(q: string): Promise<RefOption[]> {
  return apiClient.get<RefOption[]>(`${BASE}/lookups/users${qs({ q })}`);
}

/** What picking a study fills on a new animal order, as Odoo's onchange did. */
export interface StudyAnimalDefaults {
  study_id: string;
  study_number: string | null;
  title: string;
  is_glp: boolean;
  study_director: RefOption | null;
  species: RefOption | null;
  strain: RefOption | null;
  duration: RefOption | null;
  date_study_start: string | null;
}

export function fetchStudyAnimalDefaults(studyId: string): Promise<StudyAnimalDefaults> {
  return apiClient.get<StudyAnimalDefaults>(`${BASE}/lookups/studies/${studyId}/animal-defaults`);
}

/** "6 M + 4 F", as the board and list show an order's animals. */
export function animalCounts(male: number, female: number): string {
  const parts = [];
  if (male) parts.push(`${male} M`);
  if (female) parts.push(`${female} F`);
  return parts.join(" + ") || "0";
}

// ── The purchase link ─────────────────────────────────────────────────────────

/** One draft RFQ per vendor from the approved requests given. */
export function createRfqs(ids: string[]): Promise<RfqResult> {
  return apiClient.post<RfqResult>(`${BASE}/item-requests/bulk/create-rfq`, { ids });
}

export function createRfqFor(id: string): Promise<RfqResult> {
  return apiClient.post<RfqResult>(`${BASE}/item-requests/${id}/create-rfq`, {});
}

/** Draft or sent RFQs to the request's vendor that it could join. */
export function fetchOpenOrders(id: string): Promise<OpenOrder[]> {
  return apiClient.get<OpenOrder[]>(`${BASE}/item-requests/${id}/open-orders`);
}

export function addToOrder(id: string, orderId: string): Promise<ItemRequest> {
  return apiClient.post<ItemRequest>(`${BASE}/item-requests/${id}/add-to-order`, {
    order_id: orderId,
  });
}

/** Off an unconfirmed RFQ; the line is deleted and the request is approved again. */
export function detachFromOrder(id: string): Promise<ItemRequest> {
  return apiClient.post<ItemRequest>(`${BASE}/item-requests/${id}/detach`, {});
}

export type BulkAction = "approve" | "reject" | "archive" | "delete";

export function bulkItemRequests(
  action: BulkAction,
  ids: string[],
  reason?: string,
  rest?: ApproveRest,
): Promise<BulkActionResult> {
  return apiClient.post<BulkActionResult>(`${BASE}/item-requests/bulk/${action}`, {
    ids,
    reason: reason || null,
    ...(rest ? { rest } : {}),
  });
}
