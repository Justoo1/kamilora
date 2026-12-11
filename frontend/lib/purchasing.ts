import { apiClient } from "./api-client";

export type PurchaseOrderState = "draft" | "sent" | "purchase" | "done" | "cancel";

export interface TaxSummary {
  id: string;
  name: string;
  amount: string;
}

export interface PurchaseOrderLine {
  id: string;
  sequence: number;
  product_id: string | null;
  /** Variant name as the products module renders it; null for non-product lines. */
  product_name: string | null;
  description: string;
  /** What the vendor calls this product (their code), printed on the RFQ/PO;
   *  null when they have none for it. */
  vendor_code?: string | null;
  product_qty: string;
  price_unit: string;
  price_subtotal: string;
  price_tax: string;
  price_total: string;
  taxes: TaxSummary[];
  qty_received: string;
  qty_billed: string;
  /** The shelf the goods go to when received (Replenish), or null for the
   *  receipt's own. Sent back unchanged when the order is saved. */
  location_dest_id: string | null;
}

export interface PurchaseOrderListItem {
  id: string;
  name: string | null;
  state: PurchaseOrderState;
  vendor_id: string;
  vendor_name: string | null;
  date_order: string;
  currency: string;
  amount_total: string;
}

export interface RelatedReceipt {
  id: string;
  name: string;
  state: string;
  scheduled_date: string | null;
  /** Goods sent back to the vendor: an outgoing transfer, on Deliveries. */
  is_return?: boolean;
}

export interface RelatedBill {
  id: string;
  number: string;
  status: string;
  date: string | null;
  amount_total: string;
}

export interface PurchaseOrder extends PurchaseOrderListItem {
  date_planned: string | null;
  currency: string;
  amount_untaxed: string;
  amount_tax: string;
  note: string | null;
  buyer_id: string | null;
  buyer_name: string | null;
  lines: PurchaseOrderLine[];
  receipts: RelatedReceipt[];
  bills: RelatedBill[];
  /** False once every line is fully received/billed — drives button visibility. */
  can_receive: boolean;
  can_bill: boolean;
  /** False while a live receipt or bill exists; reverting would strand them. */
  can_reset: boolean;
  can_cancel: boolean;
}

export interface PurchaseOrderCreatePayload {
  vendor_id: string;
  date_order: string;
  date_planned?: string;
  currency?: string;
  note?: string;
  lines?: Array<{
    product_id?: string;
    description: string;
    product_qty: number;
    price_unit: number;
    product_uom_id?: string;
    tax_ids?: string[];
    location_dest_id?: string | null;
  }>;
}

/**
 * Fields omitted are left untouched; `null` explicitly clears a value.
 * Supplying `lines` replaces the whole line set.
 */
export interface PurchaseOrderUpdatePayload {
  vendor_id?: string;
  date_order?: string;
  date_planned?: string | null;
  currency?: string;
  note?: string | null;
  lines?: PurchaseOrderCreatePayload["lines"];
}

export interface Page<T> {
  items: T[];
  total: number;
  pages: number;
  page: number;
  size: number;
}

/** Backend `PURCHASE_ORDER_SORT_COLUMNS` keys, label-ordered for the "Sort
 *  by" dropdown — kept in sync by hand since the set rarely changes. */
export const PURCHASE_ORDER_SORT_FIELDS: { value: string; label: string }[] = [
  { value: "created_at", label: "Date Created" },
  { value: "name", label: "Reference" },
  { value: "state", label: "Status" },
  { value: "date_order", label: "Order Date" },
  { value: "date_planned", label: "Planned Date" },
  { value: "amount_total", label: "Total" },
];

export async function fetchPurchaseOrders(params?: {
  state?: PurchaseOrderState[];
  vendor_id?: string;
  search?: string;
  /** A column key (see `PURCHASE_ORDER_SORT_FIELDS`), optionally "-"-prefixed
   *  for descending — the same convention `chem_inventory`'s own `sort`
   *  uses. */
  sort?: string;
  page?: number;
  size?: number;
}): Promise<Page<PurchaseOrderListItem>> {
  const searchParams = new URLSearchParams();
  if (params?.state) params.state.forEach(s => searchParams.append("state", s));
  if (params?.vendor_id) searchParams.append("vendor_id", params.vendor_id);
  if (params?.search) searchParams.append("search", params.search);
  if (params?.sort) searchParams.append("sort", params.sort);
  if (params?.page) searchParams.append("page", params.page.toString());
  if (params?.size) searchParams.append("size", params.size.toString());

  const query = searchParams.toString();
  return apiClient.get(`/purchase/orders${query ? "?" + query : ""}`);
}

export async function getPurchaseOrder(orderId: string): Promise<PurchaseOrder> {
  return apiClient.get(`/purchase/orders/${orderId}`);
}

export async function createPurchaseOrder(data: PurchaseOrderCreatePayload): Promise<PurchaseOrder> {
  return apiClient.post("/purchase/orders", data);
}

export async function updatePurchaseOrder(
  orderId: string,
  data: PurchaseOrderUpdatePayload
): Promise<PurchaseOrder> {
  return apiClient.patch(`/purchase/orders/${orderId}`, data);
}

export async function deletePurchaseOrder(orderId: string): Promise<void> {
  return apiClient.delete(`/purchase/orders/${orderId}`);
}

export async function bulkDeletePurchaseOrders(orderIds: string[]): Promise<void> {
  return apiClient.post("/purchase/orders/bulk-delete", { ids: orderIds });
}

export async function confirmPurchaseOrder(orderId: string): Promise<PurchaseOrder> {
  return apiClient.post(`/purchase/orders/${orderId}/confirm`, {});
}

export async function cancelPurchaseOrder(orderId: string): Promise<PurchaseOrder> {
  return apiClient.post(`/purchase/orders/${orderId}/cancel`, {});
}

export async function sendRFQ(orderId: string): Promise<PurchaseOrder> {
  return apiClient.post(`/purchase/orders/${orderId}/send`, {});
}

export async function resetToDraft(orderId: string): Promise<PurchaseOrder> {
  return apiClient.post(`/purchase/orders/${orderId}/reset-to-draft`, {});
}

export function fetchPurchaseOrderPdf(orderId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(`/purchase/orders/${orderId}/pdf?inline=${inline}`);
}

export interface PurchaseReceipt {
  id: string;
  name: string;
  state: string;
  line_count: number;
  total_qty: string;
}

export interface PurchaseBill {
  id: string;
  number: string;
  status: string;
  line_count: number;
  amount_total: string;
}

/** Creates an incoming picking for whatever is still outstanding on the order. */
export async function createReceiptFromPO(
  orderId: string,
  data: { scheduled_date?: string; line_ids?: string[] } = {}
): Promise<PurchaseReceipt> {
  return apiClient.post(`/purchase/orders/${orderId}/create-receipt`, data);
}

/** Creates a draft vendor bill for whatever is still unbilled on the order. */
export async function createBillFromPO(
  orderId: string,
  data: {
    journal_id: string;
    account_id: string;
    date: string;
    due_date?: string;
    line_ids?: string[];
  }
): Promise<PurchaseBill> {
  return apiClient.post(`/purchase/orders/${orderId}/create-bill`, data);
}

export const PO_STATE_LABELS: Record<PurchaseOrderState, string> = {
  draft: "Draft",
  sent: "Sent",
  purchase: "Purchase Order",
  done: "Done",
  cancel: "Cancelled",
};

export const PO_STATE_COLORS: Record<PurchaseOrderState, string> = {
  draft: "bg-slate-100 text-slate-800 dark:bg-slate-900 dark:text-slate-200",
  sent: "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200",
  purchase: "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200",
  done: "bg-teal-100 text-teal-800 dark:bg-teal-900 dark:text-teal-200",
  cancel: "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200",
};
