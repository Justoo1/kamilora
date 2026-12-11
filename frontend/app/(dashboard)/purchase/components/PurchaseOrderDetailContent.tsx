"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  Loader2,
  Plus,
  Trash2,
  Pencil,
  Printer,
  Truck,
  Receipt,
  AlertCircle,
} from "lucide-react";

import {
  getPurchaseOrder,
  updatePurchaseOrder,
  confirmPurchaseOrder,
  cancelPurchaseOrder,
  sendRFQ,
  resetToDraft,
  fetchPurchaseOrderPdf,
  createReceiptFromPO,
  createBillFromPO,
  PO_STATE_LABELS,
  PO_STATE_COLORS,
  type PurchaseOrder,
} from "@/lib/purchasing";
import { PICKING_STATE_LABELS, type PickingState } from "@/lib/inventory";
import { getPartners } from "@/lib/partners";
import { searchProducts, selectSeller, type ProductSearchResult } from "@/lib/products";
import { formatCurrency, fetchTaxes, fetchJournals, fetchAccounts } from "@/lib/accounting";
import { computeLineAmounts } from "@/lib/tax-math";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
// import { Button } from "@/components/ui/button";
// import { Input } from "@/components/ui/input";
import { TestSystemIntakeCell } from "./TestSystemIntakeCell";
import { TaxSelect } from "@/components/shared/TaxSelect";
// Owned by Supply Ordering; renders nothing for an order with no item requests.
import { PurchaseOrderRequests } from "@/app/(dashboard)/supply/components/PurchaseOrderRequests";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";

const inputCls =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

interface PurchaseOrderDetailContentProps {
  orderId: string;
}

type TabType = "product" | "other";

const CURRENCIES = ["USD", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "CNY", "INR", "KES"];

/** Editable copy of a line — `id` is local only, used as a React key. */
interface DraftLine {
  id: string;
  product_id: string | null;
  description: string;
  product_qty: number;
  price_unit: number;
  tax_ids: string[];
  /** Kept as loaded so a save does not drop the shelf Replenish set. */
  location_dest_id: string | null;
}

interface DraftForm {
  vendor_id: string;
  date_order: string;
  date_planned: string;
  currency: string;
  note: string;
  lines: DraftLine[];
}

function toDraftForm(order: PurchaseOrder): DraftForm {
  return {
    vendor_id: order.vendor_id,
    date_order: order.date_order,
    date_planned: order.date_planned ?? "",
    currency: order.currency,
    note: order.note ?? "",
    lines: order.lines.map((line) => ({
      id: line.id,
      product_id: line.product_id,
      description: line.description,
      product_qty: parseFloat(line.product_qty),
      price_unit: parseFloat(line.price_unit),
      tax_ids: line.taxes.map((t) => t.id),
      location_dest_id: line.location_dest_id ?? null,
    })),
  };
}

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

function ReadonlyValue({ children }: { children: React.ReactNode }) {
  return <p className="mt-1 text-sm font-medium text-foreground">{children}</p>;
}

function SectionCard({
  title,
  children,
  className,
}: {
  title: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    // shrink-0 matters: these are flex items in a `flex flex-col` scroll
    // container, so they default to flex-shrink:1. Once the content is taller
    // than the viewport the cards would compress, and the Line Items card
    // (which needs overflow-hidden for its rounded corners and the table's
    // horizontal scroll) would clip its own footer — hiding the totals.
    // Keeping natural height makes the container scroll instead.
    <div
      className={cn("shrink-0 rounded-xl border border-border bg-card", className)}
    >
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
          {title}
        </h2>
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

export function PurchaseOrderDetailContent({ orderId }: PurchaseOrderDetailContentProps) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { decimalAccuracy, formatDate } = useSettings();

  const [selectedTab, setSelectedTab] = useState<TabType>("product");
  const [draft, setDraft] = useState<DraftForm | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [billOpen, setBillOpen] = useState(false);
  const [billJournalId, setBillJournalId] = useState("");
  const [billAccountId, setBillAccountId] = useState("");
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const isEditing = draft !== null;

  // The order can't be raised after the delivery it's planning for. Mirrors
  // the API rule (`_guard_order_dates`) so the form rejects it before submit.
  const datesOutOfOrder = Boolean(
    draft?.date_planned && draft?.date_order && draft.date_planned < draft.date_order
  );

  const { data: order, isLoading } = useQuery({
    queryKey: queryKeys.purchase.order(orderId),
    queryFn: () => getPurchaseOrder(orderId),
  });

  // What the vendor calls each product, as printed on the RFQ/PO. Worked out by
  // the server when lines are saved, so only shown once saved, and only when
  // some line has one (a vendor with no codes shows no empty column).
  const showVendorCodes =
    !isEditing && (order?.lines ?? []).some((line) => Boolean(line.vendor_code));

  // Only needed for the edit-mode dropdowns.
  const { data: vendorsData, isLoading: vendorsLoading } = useQuery({
    queryKey: ["vendors"],
    queryFn: () => getPartners({ is_vendor: true, size: 100 }),
    enabled: isEditing,
  });

  const { data: productsData } = useQuery({
    queryKey: ["products"],
    queryFn: () => searchProducts("", { limit: 100 }),
    enabled: isEditing,
  });

  const { data: taxesData } = useQuery({
    queryKey: queryKeys.accounting.taxes(),
    queryFn: () => fetchTaxes(),
    enabled: isEditing,
  });

  // Sale-only taxes are rejected by the backend, so don't offer them.
  const purchaseTaxes = (taxesData ?? []).filter(
    (t) => t.type_tax_use === "purchase" || t.type_tax_use === "none"
  );

  const vendors = vendorsData?.items ?? [];
  const products = (productsData ?? [])
    .filter((p: ProductSearchResult) => p.variant_id)
    .map((p: ProductSearchResult) => ({
      id: p.variant_id!,
      name: p.display_name,
      product_tmpl_id: p.product_tmpl_id,
    }));

  // A state transition moves the order between the RFQ and Purchase Orders
  // lists, so invalidate every purchase query — not just this detail view.
  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.purchase.all() });
    // Every action on the order is on its Audit Trail; show it in place (CB-25).
    window.dispatchEvent(
      new CustomEvent(SYNAPSE_CHATTER_EVENT, {
        detail: { res_model: "purchase.order", res_id: orderId },
      }),
    );
  };

  const saveMutation = useMutation({
    mutationFn: async () => {
      if (!draft) throw new Error("Nothing to save");
      return updatePurchaseOrder(orderId, {
        vendor_id: draft.vendor_id,
        date_order: draft.date_order,
        // null (not undefined) so clearing a field actually clears it server-side
        date_planned: draft.date_planned || null,
        currency: draft.currency,
        note: draft.note || null,
        lines: draft.lines.map((line) => ({
          product_id: line.product_id ?? undefined,
          description: line.description,
          product_qty: line.product_qty,
          price_unit: line.price_unit,
          tax_ids: line.tax_ids,
          location_dest_id: line.location_dest_id,
        })),
      });
    },
    onSuccess: () => {
      setDraft(null);
      setFormError(null);
      invalidateAll();
    },
  });

  const confirmMutation = useMutation({
    mutationFn: () => confirmPurchaseOrder(orderId),
    onSuccess: invalidateAll,
  });

  const cancelMutation = useMutation({
    mutationFn: () => cancelPurchaseOrder(orderId),
    onSuccess: invalidateAll,
  });

  const sendRFQMutation = useMutation({
    mutationFn: () => sendRFQ(orderId),
    onSuccess: invalidateAll,
  });

  const resetMutation = useMutation({
    mutationFn: () => resetToDraft(orderId),
    onSuccess: invalidateAll,
  });

  // Bill needs a journal and an expense account — a PO line carries neither.
  const { data: journalsData } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    enabled: billOpen,
  });
  const { data: accountsData } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccounts(),
    enabled: billOpen,
  });

  const journals = journalsData ?? [];
  const expenseAccounts = (accountsData ?? []).filter(
    (a) => a.type === "expense" || a.type === "income"
  );

  const receiptMutation = useMutation({
    mutationFn: () => createReceiptFromPO(orderId),
    onSuccess: (receipt) => {
      setActionError(null);
      setActionMessage(`Receipt ${receipt.name} created (${receipt.line_count} line(s)).`);
      invalidateAll();
    },
    onError: (e: unknown) => {
      setActionMessage(null);
      setActionError(e instanceof Error ? e.message : "Failed to create receipt");
    },
  });

  const billMutation = useMutation({
    mutationFn: () =>
      createBillFromPO(orderId, {
        journal_id: billJournalId,
        account_id: billAccountId,
        date: new Date().toISOString().split("T")[0],
      }),
    onSuccess: (bill) => {
      setActionError(null);
      setActionMessage(`Draft bill created (${bill.line_count} line(s)).`);
      setBillOpen(false);
      invalidateAll();
    },
    onError: (e: unknown) => {
      setActionError(e instanceof Error ? e.message : "Failed to create bill");
    },
  });

  if (isLoading) {
    return (
      <div className="flex flex-col h-full">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0 animate-pulse">
          <div className="flex flex-col gap-1.5">
            <div className="h-2.5 bg-muted rounded w-16" />
            <div className="h-4 bg-muted rounded w-40" />
          </div>
        </div>
        <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-5xl mx-auto w-full">
          <div className="rounded-xl border border-border bg-card p-5 animate-pulse">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <div key={i} className="flex flex-col gap-1.5">
                  <div className="h-2.5 bg-muted rounded w-16" />
                  <div className="h-3.5 bg-muted rounded w-24" />
                </div>
              ))}
            </div>
          </div>
          <div className="h-48 rounded-xl border border-border bg-muted animate-pulse" />
        </div>
      </div>
    );
  }

  if (!order) {
    return (
      <div className="flex flex-col h-full">
        <div className="flex items-center px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
          <button
            onClick={() => router.back()}
            className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors"
          >
            <ArrowLeft className="size-3.5" /> Back
          </button>
        </div>
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> Purchase order not found.
        </div>
      </div>
    );
  }

  const isDraft = order.state === "draft";

  const updateLine = (
    id: string,
    field: keyof DraftLine,
    value: string | number | string[] | null
  ) => {
    setDraft((prev) =>
      prev
        ? {
            ...prev,
            lines: prev.lines.map((line) =>
              line.id === id ? { ...line, [field]: value } : line
            ),
          }
        : prev
    );
  };

  /**
   * Picking a product fills the description from it — the line still says
   * what it is even if the product is swapped or cleared afterward. It also
   * pulls the vendor's price on file, the same lookup the server falls back
   * to when a line is saved with no price of its own (`_default_price_from_supplier`).
   * Left alone if there's no vendor yet, or no price on file for this vendor.
   */
  const selectLineProduct = (id: string, productId: string | null) => {
    const product = products.find((p) => p.id === productId);
    setDraft((prev) =>
      prev
        ? {
            ...prev,
            lines: prev.lines.map((line) =>
              line.id === id
                ? { ...line, product_id: productId, description: product?.name ?? line.description }
                : line
            ),
          }
        : prev
    );

    const currentVendorId = draft?.vendor_id;
    if (!productId || !product?.product_tmpl_id || !currentVendorId) return;
    selectSeller(product.product_tmpl_id, { partner_id: currentVendorId, variant_id: productId })
      .then((seller) => {
        const price = seller ? Number(seller.price) : 0;
        if (!(price > 0)) return;
        setDraft((prev) =>
          prev
            ? {
                ...prev,
                lines: prev.lines.map((line) =>
                  line.id === id ? { ...line, price_unit: price } : line
                ),
              }
            : prev
        );
      })
      .catch(() => {
        // No vendor price on file — leave the unit price for the user to fill in.
      });
  };

  const addLine = () => {
    setDraft((prev) =>
      prev
        ? {
            ...prev,
            lines: [
              ...prev.lines,
              {
                id: `new-${Date.now()}`,
                product_id: null,
                description: "",
                product_qty: 1,
                price_unit: 0,
                tax_ids: [],
                location_dest_id: null,
              },
            ],
          }
        : prev
    );
  };

  const removeLine = (id: string) => {
    setDraft((prev) =>
      prev ? { ...prev, lines: prev.lines.filter((line) => line.id !== id) } : prev
    );
  };

  const handleViewPdf = async () => {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchPurchaseOrderPdf(orderId, true);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } finally {
      setPdfLoading(false);
    }
  };

  const handleSave = () => {
    if (!draft) return;
    setFormError(null);
    if (!draft.vendor_id.trim()) {
      setFormError("Vendor is required");
      return;
    }
    if (draft.lines.length === 0) {
      setFormError("At least one line item is required");
      return;
    }
    if (draft.lines.some((l) => !l.description.trim())) {
      setFormError("All line items must have a description");
      return;
    }
    if (draft.lines.some((l) => !l.product_id)) {
      setFormError("Every line item must have a product");
      return;
    }
    // Matches the server: quantity > 0, unit price >= 0.
    if (draft.lines.some((l) => !(l.product_qty > 0))) {
      setFormError("Quantity must be greater than zero on every line");
      return;
    }
    if (draft.lines.some((l) => !(l.price_unit > 0))) {
      setFormError("Unit price must be greater than zero on every line");
      return;
    }
    if (datesOutOfOrder) {
      setFormError("Planned delivery cannot be earlier than the order date");
      return;
    }
    saveMutation.mutate();
  };

  /** Live preview of a line's amounts while editing; the server recomputes on save. */
  const lineAmounts = (line: DraftLine) =>
    computeLineAmounts(
      purchaseTaxes.filter((t) => line.tax_ids.includes(t.id)),
      line.product_qty,
      line.price_unit
    );

  const draftTotals = (draft?.lines ?? []).reduce(
    (acc, line) => {
      const { subtotal, tax, total } = lineAmounts(line);
      return {
        subtotal: acc.subtotal + subtotal,
        tax: acc.tax + tax,
        total: acc.total + total,
      };
    },
    { subtotal: 0, tax: 0, total: 0 }
  );

  const saveError =
    formError ??
    (saveMutation.error instanceof Error ? saveMutation.error.message : null);

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-3">
          <button
            onClick={() => router.back()}
            className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 transition-colors"
          >
            <ArrowLeft className="size-3.5" />
          </button>
          <div>
            <p className="text-[11px] text-muted-foreground">Purchasing</p>
            <div className="flex items-center gap-2">
              <h1 className="text-base font-semibold text-foreground leading-tight">
                {order.name ?? "Draft"}
              </h1>
              <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-medium", PO_STATE_COLORS[order.state])}>
                {PO_STATE_LABELS[order.state]}
              </span>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {isEditing ? (
            <>
              <button
                onClick={() => {
                  setDraft(null);
                  setFormError(null);
                  saveMutation.reset();
                }}
                disabled={saveMutation.isPending}
                className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleSave}
                disabled={
                  saveMutation.isPending ||
                  datesOutOfOrder ||
                  (draft?.lines.some((l) => !l.product_id) ?? false)
                }
                className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
              >
                {saveMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                {saveMutation.isPending ? "Saving…" : "Save"}
              </button>
            </>
          ) : (
            <>
              <button
                onClick={handleViewPdf}
                disabled={pdfLoading}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {pdfLoading ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
                {pdfLoading ? "Generating…" : "Print"}
              </button>
              {isDraft && (
                <>
                  <button
                    onClick={() => sendRFQMutation.mutate()}
                    disabled={sendRFQMutation.isPending}
                    className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
                  >
                    {sendRFQMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                    {sendRFQMutation.isPending ? "Sending…" : "Send RFQ"}
                  </button>
                  <button
                    onClick={() => confirmMutation.mutate()}
                    disabled={confirmMutation.isPending}
                    className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                  >
                    {confirmMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                    {confirmMutation.isPending ? "Confirming…" : "Confirm"}
                  </button>
                </>
              )}
              {order.state === "sent" && (
                <button
                  onClick={() => confirmMutation.mutate()}
                  disabled={confirmMutation.isPending}
                  className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                >
                  {confirmMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                  {confirmMutation.isPending ? "Confirming…" : "Confirm"}
                </button>
              )}
              {/* Hidden once everything is received/billed — the API would
                  reject the action anyway. */}
              {order.can_receive && (
                <button
                  onClick={() => receiptMutation.mutate()}
                  disabled={receiptMutation.isPending}
                  className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
                >
                  {receiptMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                  {receiptMutation.isPending ? "Receiving…" : "Receive"}
                </button>
              )}
              {order.can_bill && (
                <button
                  onClick={() => {
                    setActionError(null);
                    setBillOpen(true);
                  }}
                  className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
                >
                  Create Bill
                </button>
              )}
              {/* Both hidden while a live receipt or bill exists — reverting
                  would strand those documents, so the API refuses it. */}
              {(order.state === "purchase" || order.state === "cancel") && order.can_reset && (
                <button
                  onClick={() => resetMutation.mutate()}
                  disabled={resetMutation.isPending}
                  className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
                >
                  {resetMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                  {resetMutation.isPending ? "Resetting…" : "Back to Draft"}
                </button>
              )}
              {["draft", "sent", "purchase"].includes(order.state) &&
                order.can_cancel && (
                  <button
                    onClick={() => cancelMutation.mutate()}
                    disabled={cancelMutation.isPending}
                    className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
                  >
                    {cancelMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                    {cancelMutation.isPending ? "Cancelling…" : "Cancel"}
                  </button>
                )}
            </>
          )}
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-5xl mx-auto w-full">
        {saveError && (
          <div className="shrink-0 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {saveError}
          </div>
        )}

        {actionError && (
          <div className="shrink-0 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {actionError}
          </div>
        )}

        {actionMessage && (
          <div className="shrink-0 flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/30 px-4 py-3 text-sm text-foreground">
            <span>{actionMessage}</span>
            <button
              onClick={() => setActionMessage(null)}
              className="text-xs text-muted-foreground hover:text-foreground"
            >
              Dismiss
            </button>
          </div>
        )}

        {billOpen && (
          <div className="shrink-0 rounded-xl border border-border bg-card p-4 flex flex-col gap-3">
            <h2 className="text-sm font-semibold text-foreground">Create Vendor Bill</h2>
            <p className="text-xs text-muted-foreground">
              Bills the outstanding quantity. A purchase order line carries no
              account of its own, so choose the expense account to book against.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <Field label="Journal" required>
                <select
                  aria-label="Journal"
                  value={billJournalId}
                  onChange={(e) => setBillJournalId(e.target.value)}
                  className={cn(inputCls, "cursor-pointer")}
                >
                  <option value="">Select a journal</option>
                  {journals.map((j) => (
                    <option key={j.id} value={j.id}>
                      {j.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Expense Account" required>
                <select
                  aria-label="Expense Account"
                  value={billAccountId}
                  onChange={(e) => setBillAccountId(e.target.value)}
                  className={cn(inputCls, "cursor-pointer")}
                >
                  <option value="">Select an account</option>
                  {expenseAccounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} — {a.name}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                onClick={() => setBillOpen(false)}
                className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={() => billMutation.mutate()}
                disabled={!billJournalId || !billAccountId || billMutation.isPending}
                className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
              >
                {billMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                {billMutation.isPending ? "Creating…" : "Create Bill"}
              </button>
            </div>
          </div>
        )}

        <div className="shrink-0 rounded-xl border border-border bg-card">
          <div className="flex items-center justify-between px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
            <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Order Details</h2>
            {isDraft && !isEditing && (
              <button
                onClick={() => setDraft(toDraftForm(order))}
                className="flex items-center gap-1.5 rounded-lg bg-primary/10 px-3 py-1.5 text-xs font-medium text-primary hover:bg-primary/20 transition-colors"
              >
                <Pencil className="size-3.5" />
                Edit
              </button>
            )}
          </div>
          <div className="px-4">
              <div className="py-4 grid grid-cols-2 sm:grid-cols-4 gap-4">
                {isEditing && draft ? (
                  <>
                    <Field label="Vendor" required>
                      <select
                        value={draft.vendor_id}
                        onChange={(e) =>
                          setDraft({ ...draft, vendor_id: e.target.value })
                        }
                        disabled={vendorsLoading}
                        className={cn(inputCls, "cursor-pointer disabled:opacity-50")}
                      >
                        <option value="">
                          {vendorsLoading ? "Loading vendors…" : "Select a vendor"}
                        </option>
                        {vendors.map((vendor) => (
                          <option key={vendor.id} value={vendor.id}>
                            {vendor.name}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field label="Order Date">
                      <input
                        type="date"
                        value={draft.date_order}
                        onChange={(e) =>
                          setDraft({ ...draft, date_order: e.target.value })
                        }
                        className={inputCls}
                      />
                    </Field>
                    <Field label="Planned Date">
                      <input
                        type="date"
                        value={draft.date_planned}
                        min={draft.date_order || undefined}
                        onChange={(e) =>
                          setDraft({ ...draft, date_planned: e.target.value })
                        }
                        className={cn(inputCls, datesOutOfOrder && "border-destructive/50 focus:ring-destructive")}
                      />
                      {datesOutOfOrder && (
                        <p className="text-xs text-destructive">
                          Planned delivery cannot be earlier than the order date.
                        </p>
                      )}
                    </Field>
                    <Field label="Currency">
                      <select
                        value={draft.currency}
                        onChange={(e) =>
                          setDraft({ ...draft, currency: e.target.value })
                        }
                        className={cn(inputCls, "cursor-pointer")}
                      >
                        {CURRENCIES.map((code) => (
                          <option key={code}>{code}</option>
                        ))}
                      </select>
                    </Field>
                  </>
                ) : (
                  <>
                    <div>
                      <p className="text-xs text-muted-foreground">Vendor</p>
                      <ReadonlyValue>{order.vendor_name || "Unknown"}</ReadonlyValue>
                    </div>
                    <div>
                      <p className="text-xs text-muted-foreground">Order Date</p>
                      <ReadonlyValue>{formatDate(order.date_order)}</ReadonlyValue>
                    </div>
                    <div>
                      <p className="text-xs text-muted-foreground">Planned Date</p>
                      <ReadonlyValue>
                        {order.date_planned ? formatDate(order.date_planned) : "—"}
                      </ReadonlyValue>
                    </div>
                    <div>
                      <p className="text-xs text-muted-foreground">Currency</p>
                      <ReadonlyValue>{order.currency}</ReadonlyValue>
                    </div>
                  </>
                )}
              </div>
          </div>
        </div>

        {/* Tabs */}
        <div className="flex items-center gap-1 border-b border-border" role="tablist">
          {([
            { key: "product", label: "Product" },
            { key: "other", label: "Other Information" },
          ] as const).map((tab) => (
            <button
              key={tab.key}
              role="tab"
              aria-selected={selectedTab === tab.key}
              onClick={() => setSelectedTab(tab.key)}
              className={cn(
                "-mb-px border-b-2 px-4 py-2 text-xs font-medium transition-colors",
                selectedTab === tab.key
                  ? "border-primary text-primary"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* ── Product tab ───────────────────────────────────────────────── */}
        {selectedTab === "product" && (
          <>
            <SectionCard title="Line Items" className="overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border bg-muted/30">
                      {/* Shown in both modes — a saved line should still say
                          which product it is, not just its description. */}
                      <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                        Product {isEditing && <span className="text-destructive">*</span>}
                      </th>
                      {showVendorCodes && (
                        <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                          Vendor Code
                        </th>
                      )}
                      <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                        Description
                      </th>
                      <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                        Qty
                      </th>
                      <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                        Unit Price
                      </th>
                      <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                        Taxes
                      </th>
                      <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                        Subtotal
                      </th>
                      {!isEditing && (
                        <>
                          <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                            Received
                          </th>
                          <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                            Billed
                          </th>
                          <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                            Tax
                          </th>
                          <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                            Total
                          </th>
                          {/* Empty heading: the cell below renders nothing at
                              all on an ordinary line, and a column called
                              "Test System" standing empty on every row of a
                              stationery order is worse than no column. */}
                          <th className="px-4 py-2.5 w-px" />
                        </>
                      )}
                      {isEditing && <th className="w-10 py-2.5" />}
                    </tr>
                  </thead>
                  <tbody>
                    {isEditing && draft
                      ? draft.lines.map((line) => (
                          <tr
                            key={line.id}
                            className="border-b border-border last:border-0 hover:bg-muted/20"
                          >
                            <td className="px-4 py-3">
                              <select
                                value={line.product_id || ""}
                                onChange={(e) =>
                                  selectLineProduct(line.id, e.target.value || null)
                                }
                                className={cn(
                                  "w-full rounded border bg-background px-2 py-1 text-sm text-foreground focus:outline-none focus:ring-1",
                                  line.product_id
                                    ? "border-border focus:ring-primary"
                                    : "border-destructive/50 focus:ring-destructive",
                                )}
                              >
                                <option value="">Select a product…</option>
                                {products.map((product) => (
                                  <option key={product.id} value={product.id}>
                                    {product.name}
                                  </option>
                                ))}
                              </select>
                            </td>
                            <td className="px-4 py-3">
                              <input
                                value={line.description}
                                onChange={(e) =>
                                  updateLine(line.id, "description", e.target.value)
                                }
                                placeholder="Item description"
                                className="w-full rounded border border-border bg-background px-2 py-1 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                              />
                            </td>
                            <td className="px-4 py-3">
                              <input
                                type="number"
                                value={line.product_qty}
                                onChange={(e) =>
                                  updateLine(
                                    line.id,
                                    "product_qty",
                                    parseFloat(e.target.value) || 0
                                  )
                                }
                                className="w-20 rounded border border-border bg-background px-2 py-1 text-right text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                                step="0.01"
                                min="0"
                              />
                            </td>
                            <td className="px-4 py-3">
                              <input
                                type="number"
                                value={line.price_unit}
                                onChange={(e) =>
                                  updateLine(
                                    line.id,
                                    "price_unit",
                                    parseFloat(e.target.value) || 0
                                  )
                                }
                                className="w-28 rounded border border-border bg-background px-2 py-1 text-right text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                                step="0.01"
                                min="0"
                              />
                            </td>
                            <td className="px-4 py-3 min-w-[9rem]">
                              <TaxSelect
                                selected={line.tax_ids}
                                taxes={purchaseTaxes}
                                emptyLabel="No purchase taxes configured"
                                onChange={(ids: string[]) =>
                                  updateLine(line.id, "tax_ids", ids)
                                }
                              />
                            </td>
                            <td className="px-4 py-3 text-right font-mono font-medium text-sm">
                              {lineAmounts(line).subtotal.toFixed(2)}
                            </td>
                            <td className="px-4 py-3">
                              <button
                                type="button"
                                onClick={() => removeLine(line.id)}
                                disabled={draft.lines.length === 1}
                                className={cn(
                                  "flex items-center justify-center size-6 rounded-lg hover:bg-destructive/10 transition-colors",
                                  draft.lines.length === 1 && "opacity-40 cursor-not-allowed"
                                )}
                              >
                                <Trash2 className="size-3.5 text-destructive" />
                              </button>
                            </td>
                          </tr>
                        ))
                      : order.lines.map((line) => (
                          <tr
                            key={line.id}
                            className="border-b border-border last:border-0 hover:bg-muted/20"
                          >
                            <td className="px-4 py-3 text-foreground">
                              {line.product_name ?? (
                                <span className="text-muted-foreground">—</span>
                              )}
                            </td>
                            {showVendorCodes && (
                              <td className="px-4 py-3 font-mono text-xs text-foreground">
                                {line.vendor_code ?? ""}
                              </td>
                            )}
                            <td className="px-4 py-3 text-foreground">{line.description}</td>
                            <td className="px-4 py-3 text-right text-foreground">
                              {parseFloat(line.product_qty).toFixed(2)}
                            </td>
                            <td className="px-4 py-3 text-right font-mono">
                              {formatCurrency(line.price_unit, order.currency, decimalAccuracy)}
                            </td>
                            <td className="px-4 py-3 text-xs text-muted-foreground">
                              {line.taxes.length > 0
                                ? line.taxes.map((t) => t.name).join(", ")
                                : "—"}
                            </td>
                            <td className="px-4 py-3 text-right font-mono">
                              {formatCurrency(line.price_subtotal, order.currency, decimalAccuracy)}
                            </td>
                            <td className="px-4 py-3 text-right text-muted-foreground">
                              {parseFloat(line.qty_received).toFixed(2)}
                            </td>
                            <td className="px-4 py-3 text-right text-muted-foreground">
                              {parseFloat(line.qty_billed).toFixed(2)}
                            </td>
                            <td className="px-4 py-3 text-right font-mono">
                              {formatCurrency(line.price_tax, order.currency, decimalAccuracy)}
                            </td>
                            <td className="px-4 py-3 text-right font-mono font-medium">
                              {formatCurrency(line.price_total, order.currency, decimalAccuracy)}
                            </td>
                            <td className="px-4 py-3 text-right whitespace-nowrap">
                              {/* Odoo's "Add to test system" button. Owned by
                                  the test_management module; renders nothing
                                  unless the product is flagged and the caller
                                  holds `intake`. */}
                              <TestSystemIntakeCell lineId={line.id} />
                            </td>
                          </tr>
                        ))}
                  </tbody>
                </table>
              </div>

              {isEditing && (
                <div className="px-4 py-3 border-t border-border bg-muted/10">
                  <button
                    type="button"
                    onClick={addLine}
                    className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
                  >
                    <Plus className="size-3.5" />
                    Add Line
                  </button>
                </div>
              )}

              {/* Totals */}
              <div className="px-4 py-4 bg-muted/20 border-t border-border">
                <div className="space-y-2 ml-auto max-w-xs">
                  {isEditing ? (
                    <>
                      <div className="flex justify-between text-sm">
                        <span className="text-muted-foreground">Subtotal:</span>
                        <span className="font-mono">{draftTotals.subtotal.toFixed(2)}</span>
                      </div>
                      <div className="flex justify-between text-sm">
                        <span className="text-muted-foreground">Tax:</span>
                        <span className="font-mono">{draftTotals.tax.toFixed(2)}</span>
                      </div>
                      <div className="flex justify-between text-base font-semibold border-t border-border pt-2 mt-2">
                        <span>Total:</span>
                        <span className="font-mono">{draftTotals.total.toFixed(2)}</span>
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="flex justify-between text-sm">
                        <span className="text-muted-foreground">Subtotal:</span>
                        <span className="font-mono">
                          {formatCurrency(order.amount_untaxed, order.currency, decimalAccuracy)}
                        </span>
                      </div>
                      <div className="flex justify-between text-sm">
                        <span className="text-muted-foreground">Tax:</span>
                        <span className="font-mono">
                          {formatCurrency(order.amount_tax, order.currency, decimalAccuracy)}
                        </span>
                      </div>
                      <div className="flex justify-between text-base font-semibold border-t border-border pt-2 mt-2">
                        <span>Total:</span>
                        <span className="font-mono">
                          {formatCurrency(order.amount_total, order.currency, decimalAccuracy)}
                        </span>
                      </div>
                    </>
                  )}
                </div>
              </div>
            </SectionCard>
          </>
        )}

        {selectedTab === "product" && !isEditing && <PurchaseOrderRequests orderId={order.id} />}

        {/* Related documents — only once something has been raised. */}
        {selectedTab === "product" &&
          !isEditing &&
          (order.receipts.length > 0 || order.bills.length > 0) && (
            <SectionCard title="Related Documents">
              <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-6">
                <div>
                  <p className="text-xs font-medium text-muted-foreground mb-2">
                    Receipts ({order.receipts.length})
                  </p>
                  {order.receipts.length === 0 ? (
                    <p className="text-sm text-muted-foreground">—</p>
                  ) : (
                    <ul className="flex flex-col gap-1.5">
                      {order.receipts.map((r) => (
                        <li key={r.id}>
                          <button
                            onClick={() =>
                              router.push(
                                `/inventory/${r.is_return ? "deliveries" : "receipts"}/${r.id}`,
                              )
                            }
                            className="flex items-center gap-1.5 text-sm text-primary hover:underline"
                          >
                            <Truck className="size-3.5 shrink-0" />
                            <span className="font-medium">{r.name}</span>
                            <span className="text-xs text-muted-foreground">
                              {r.is_return ? "Return · " : ""}
                              {PICKING_STATE_LABELS[r.state as PickingState] ?? r.state}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div>
                  <p className="text-xs font-medium text-muted-foreground mb-2">
                    Bills ({order.bills.length})
                  </p>
                  {order.bills.length === 0 ? (
                    <p className="text-sm text-muted-foreground">—</p>
                  ) : (
                    <ul className="flex flex-col gap-1.5">
                      {order.bills.map((b) => (
                        <li key={b.id}>
                          <button
                            onClick={() => router.push(`/accounting/bills/${b.id}`)}
                            className="flex items-center gap-1.5 text-sm text-primary hover:underline"
                          >
                            <Receipt className="size-3.5 shrink-0" />
                            {/* A draft bill has no number yet — it reads "/". */}
                            <span className="font-medium">
                              {b.number && b.number !== "/" ? b.number : "Draft bill"}
                            </span>
                            <span className="text-xs text-muted-foreground">
                              {b.status}
                            </span>
                            <span className="text-xs font-mono text-muted-foreground">
                              {formatCurrency(b.amount_total, order.currency, decimalAccuracy)}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </SectionCard>
          )}

        {/* ── Other Information tab ─────────────────────────────────────── */}
        {selectedTab === "other" && (
          <SectionCard title="Other Information">
            <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <p className="text-xs text-muted-foreground">Purchase Representative</p>
                <ReadonlyValue>{order.buyer_name || "—"}</ReadonlyValue>
              </div>

              <div />

              <div className="sm:col-span-2">
                {isEditing && draft ? (
                  <Field label="Notes">
                    <textarea
                      value={draft.note}
                      onChange={(e) => setDraft({ ...draft, note: e.target.value })}
                      placeholder="Add any additional notes…"
                      rows={4}
                      className={cn(inputCls, "w-full resize-none")}
                    />
                  </Field>
                ) : (
                  <>
                    <p className="text-xs text-muted-foreground">Notes</p>
                    <p className="mt-1 text-sm text-foreground whitespace-pre-wrap">
                      {order.note || "—"}
                    </p>
                  </>
                )}
              </div>
            </div>
          </SectionCard>
        )}

        {/* Who did what to the order, and when (2026-10-20). */}
        <div className="pt-2">
          <Chatter resModel="purchase.order" resId={order.id} />
        </div>
      </div>
    </div>
  );
}
