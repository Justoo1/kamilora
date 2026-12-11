"use client";

import { useState, useRef, useEffect } from "react";
import { useParams, useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  CheckCircle,
  Mail,
  XCircle,
  Lock,
  Unlock,
  Printer,
  AlertCircle,
  Plus,
  Trash2,
  Loader2,
  Pencil,
  Check,
  X,
  FileText,
  ExternalLink,
  Receipt,
  ChevronDown,
  RotateCcw,
  RotateCw,
  ThumbsDown,
  Maximize2,
} from "lucide-react";

import {
  getSaleOrder,
  updateSaleOrder,
  confirmSaleOrder,
  cancelSaleOrder,
  lockSaleOrder,
  unlockSaleOrder,
  resetSaleOrderToDraft,
  markSaleOrderLost,
  restoreSaleOrder,
  fetchSaleTags,
  formatProbability,
  fetchSaleOrderPdf,
  addSaleOrderLine,
  updateSaleOrderLine,
  deleteSaleOrderLine,
  addSaleOrderInvoiceScheduleLine,
  updateSaleOrderInvoiceScheduleLine,
  deleteSaleOrderInvoiceScheduleLine,
  createSaleOrderInvoice,
  SALE_STATE_LABELS,
  SALE_STATE_COLORS,
  type SaleOrderLineCreatePayload,
  type SaleOrderLineUpdatePayload,
  type SaleOrderUpdatePayload,
  type SaleOrderCreateInvoicePayload,
  type SaleOrderInvoiceScheduleLineCreatePayload,
  type SaleOrderMarkLostPayload,
} from "@/lib/sales";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { RichTextView } from "@/components/shared/RichTextView";
import { Modal } from "@/components/shared/Modal";
import { isRichTextEmpty, richTextToPlain } from "@/lib/rich-text";
import { MarkLostDialog } from "./MarkLostDialog";
import { SendQuotationPanel } from "./SendQuotationPanel";
import { fetchJournals, fetchAccounts, fetchTaxes, formatCurrency, formatQuantity, cleanDecimalInput } from "@/lib/accounting";
import { getPartners } from "@/lib/partners";
import { listUserDirectory } from "@/lib/user-directory";
import { useSettings } from "@/context/settings-context";
import { fetchProductTemplates, fetchProductVariants, fetchProductVariant } from "@/lib/products";
import { fetchInvoiceScheduleTemplates } from "@/lib/study-radar";
import { queryKeys } from "@/lib/query-keys";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { cn } from "@/lib/utils";

// A line has to be worth something. The API enforces this; the form mirrors it
// so the rule is visible while typing rather than only on submit.

function isPositive(value: string | undefined): boolean {
  const n = parseFloat(value ?? "");
  return Number.isFinite(n) && n > 0;
}

function isValidDiscount(value: string | undefined): boolean {
  const n = parseFloat(value ?? "0");
  return Number.isFinite(n) && n >= 0 && n <= 100;
}

/** The subtotal a line would carry, rounded to 2dp the way the API rounds it. */
function lineSubtotal(qty: string | undefined, price: string | undefined, discount: string | undefined): number {
  const q = parseFloat(qty ?? "");
  const p = parseFloat(price ?? "");
  const d = parseFloat(discount ?? "0");
  if (!Number.isFinite(q) || !Number.isFinite(p) || !Number.isFinite(d)) return NaN;
  return Math.round(q * p * (1 - d / 100) * 100) / 100;
}

/** Every rule the API applies to a line, in one place. */
function lineHasValue(fields: { qty?: string; price_unit?: string; discount?: string }): boolean {
  if (!isPositive(fields.qty) || !isPositive(fields.price_unit) || !isValidDiscount(fields.discount)) {
    return false;
  }
  const subtotal = lineSubtotal(fields.qty, fields.price_unit, fields.discount);
  return Number.isFinite(subtotal) && subtotal > 0;
}

/** A quotation cannot expire before it was raised. Mirrors the API rule. */
function datesOutOfOrder(dateOrder: string | undefined, validityDate: string | null | undefined): boolean {
  if (!dateOrder || !validityDate) return false;
  return validityDate < dateOrder;
}

/** Why a line is rejected, or null when it is fine. */
function lineValueError(fields: { qty?: string; price_unit?: string; discount?: string }): string | null {
  if (!isPositive(fields.qty)) return "Quantity must be greater than zero.";
  if (!isPositive(fields.price_unit)) return "Unit price must be greater than zero.";
  if (!isValidDiscount(fields.discount)) return "Discount must be between 0 and 100 percent.";
  if (!lineHasValue(fields)) return "This line works out to zero. Adjust quantity, price or discount.";
  return null;
}

/** A stage percentage: greater than zero, at most 100. Mirrors the API's own
 * `gt=0, le=100` bound on `SaleOrderInvoiceScheduleLineCreate.percentage`. */
function isValidPercentage(value: string | undefined): boolean {
  const n = parseFloat(value ?? "");
  return Number.isFinite(n) && n > 0 && n <= 100;
}

/** The schedule's own ceiling: the total across every OTHER line, plus this
 * one, must not exceed 100% — mirrors `_guard_invoice_schedule_total`. */
function scheduleTotal(lines: { id: string; percentage: string }[], excludeLineId?: string): number {
  return lines.reduce(
    (sum, line) => (line.id === excludeLineId ? sum : sum + (parseFloat(line.percentage) || 0)),
    0,
  );
}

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

interface TaxOption { id: string; name: string; }

function TaxSelect({ options, value, onChange }: {
  options: TaxOption[];
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handle(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, []);

  const label = value.length === 0
    ? "No tax"
    : options.filter((o) => value.includes(o.id)).map((o) => o.name).join(", ");

  function toggle(id: string) {
    onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id]);
  }

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex items-center justify-between gap-2 w-full min-w-[130px] rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground hover:bg-muted/30 focus:outline-none focus:ring-1 focus:ring-primary transition-colors"
      >
        <span className={cn("truncate text-xs", value.length === 0 && "text-muted-foreground")}>{label}</span>
        <ChevronDown className={cn("size-3.5 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="absolute z-20 mt-1 w-full min-w-[160px] rounded-lg border border-border bg-card shadow-md py-1">
          {options.length === 0 ? (
            <p className="px-3 py-2 text-xs text-muted-foreground">No sale taxes defined</p>
          ) : (
            options.map((tax) => (
              <label
                key={tax.id}
                className="flex items-center gap-2.5 px-3 py-2 text-xs text-foreground cursor-pointer hover:bg-muted/40 select-none"
              >
                <input
                  type="checkbox"
                  checked={value.includes(tax.id)}
                  onChange={() => toggle(tax.id)}
                  className="size-3.5 accent-primary shrink-0"
                />
                {tax.name}
              </label>
            ))
          )}
        </div>
      )}
    </div>
  );
}

export function SaleOrderDetailContent() {
  const params = useParams();
  const router = useRouter();
  const qc = useQueryClient();
  const id = params.id as string;
  const { decimalAccuracy } = useSettings();

  const [addingLine, setAddingLine] = useState(false);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [selectedTemplateId, setSelectedTemplateId] = useState("");
  // Mirrors `selectedTemplateId`, but for the Product dropdown on a line
  // being edited rather than a new one — separate state because both can be
  // open (and showing different products) at once.
  const [editSelectedTemplateId, setEditSelectedTemplateId] = useState("");
  const [editingLineId, setEditingLineId] = useState<string | null>(null);
  const [editingHeader, setEditingHeader] = useState(false);
  const [headerForm, setHeaderForm] = useState<SaleOrderUpdatePayload>({});
  const [activeTab, setActiveTab] = useState<"detail" | "invoice_schedule" | "other">("detail");
  const [addingScheduleLine, setAddingScheduleLine] = useState(false);
  const [scheduleLineForm, setScheduleLineForm] = useState<SaleOrderInvoiceScheduleLineCreatePayload>({
    stage_id: "",
    stage_name: "",
    percentage: "",
  });
  const [editingScheduleLineId, setEditingScheduleLineId] = useState<string | null>(null);
  const [scheduleEditForm, setScheduleEditForm] = useState<SaleOrderInvoiceScheduleLineCreatePayload>({
    stage_id: "",
    stage_name: "",
    percentage: "",
  });
  const [invoiceModalOpen, setInvoiceModalOpen] = useState(false);
  const [markLostOpen, setMarkLostOpen] = useState(false);
  const [sendPanelOpen, setSendPanelOpen] = useState(false);
  const [invoiceForm, setInvoiceForm] = useState<SaleOrderCreateInvoicePayload>({
    journal_id: "",
    account_id: "",
    invoice_date: new Date().toISOString().slice(0, 10),
    due_date: null,
  });
  const [editForm, setEditForm] = useState<SaleOrderLineUpdatePayload & { description: string; qty: string; price_unit: string; discount: string; tax_ids: string[] }>({
    description: "",
    qty: "1",
    price_unit: "0",
    discount: "0",
    tax_ids: [],
  });
  const [lineForm, setLineForm] = useState<SaleOrderLineCreatePayload>({
    description: "",
    qty: "1",
    price_unit: "0",
    discount: "0",
    tax_ids: [],
  });

  // Rich-text description editor, shared between the "Add Line" row and an
  // existing line's inline edit — a full WYSIWYG with tables doesn't fit
  // either row, so it opens in a wide modal instead (mirrors
  // InvoiceLineEditor's own per-line description editor).
  const [descEditTarget, setDescEditTarget] = useState<"add" | "edit" | null>(null);
  const [descDraft, setDescDraft] = useState("");
  const [viewDescHtml, setViewDescHtml] = useState<string | null>(null);

  function openDescriptionEditor(target: "add" | "edit") {
    setDescDraft(target === "add" ? lineForm.description : editForm.description);
    setDescEditTarget(target);
  }

  function saveDescription() {
    if (descEditTarget === "add") setLineForm({ ...lineForm, description: descDraft });
    else if (descEditTarget === "edit") setEditForm({ ...editForm, description: descDraft });
    setDescEditTarget(null);
    setDescDraft("");
  }

  const { data: productsData } = useQuery({
    queryKey: queryKeys.products.templates({ size: 100 }),
    queryFn: () => fetchProductTemplates({ size: 100 }),
    staleTime: 5 * 60 * 1000,
  });
  const products = productsData?.items ?? [];

  const { data: variants = [] } = useQuery({
    queryKey: queryKeys.products.variants(selectedTemplateId),
    queryFn: () => fetchProductVariants(selectedTemplateId).then((p) => p.items),
    enabled: !!selectedTemplateId,
    staleTime: 5 * 60 * 1000,
  });

  const { data: editVariants = [] } = useQuery({
    queryKey: queryKeys.products.variants(editSelectedTemplateId),
    queryFn: () => fetchProductVariants(editSelectedTemplateId).then((p) => p.items),
    enabled: !!editSelectedTemplateId,
    staleTime: 5 * 60 * 1000,
  });

  const { data: journals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: fetchJournals,
    enabled: invoiceModalOpen,
    staleTime: 5 * 60 * 1000,
  });

  const { data: accounts = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccounts(),
    enabled: invoiceModalOpen,
    staleTime: 5 * 60 * 1000,
  });

  const saleJournals = journals.filter((j) => j.type === "sale");
  const incomeAccounts = accounts.filter((a) => a.type === "income");

  const { data: allTaxes = [] } = useQuery({
    queryKey: queryKeys.accounting.taxes(),
    queryFn: () => fetchTaxes(),
    staleTime: 5 * 60 * 1000,
  });
  const saleTaxes = allTaxes.filter((t) => t.type_tax_use === "sale" && t.active);

  const { data: partnersData } = useQuery({
    queryKey: queryKeys.partners.list({ is_customer: true, size: 100 }),
    queryFn: () => getPartners({ is_customer: true, size: 100 }),
    enabled: editingHeader,
    staleTime: 5 * 60 * 1000,
  });
  const partners = partnersData?.items ?? [];

  // Assigning accountability, so only accounts that can actually log in to act
  // are offered — the rule listUserDirectory documents for this kind of picker.
  const { data: directoryUsers = [] } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listUserDirectory({ activeOnly: true }),
    enabled: editingHeader,
    staleTime: 5 * 60 * 1000,
  });

  function handleTemplateChange(templateId: string) {
    setSelectedTemplateId(templateId);
    const template = products.find((p) => p.id === templateId);
    setLineForm((prev) => ({
      ...prev,
      description: template?.name ?? prev.description,
      price_unit: template?.list_price ?? prev.price_unit,
      product_id: null,
    }));
  }

  const { data: order, isLoading, isError } = useQuery({
    queryKey: queryKeys.sales.order(id),
    queryFn: () => getSaleOrder(id),
    staleTime: 0,
  });

  // The Invoice Schedule tab's stage picker — Projects' own Invoice
  // Schedule Config, reused rather than duplicated here. Only fetched once
  // the order is actually a Study Sale, since a plain order has no use for it
  // and a caller without Projects' `view_financials` permission would
  // otherwise see a 403 for no reason.
  const { data: stages = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.invoiceTemplates({}),
    queryFn: () => fetchInvoiceScheduleTemplates(),
    enabled: !!order?.study_sale,
    staleTime: 5 * 60 * 1000,
  });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: queryKeys.sales.order(id) });
    qc.invalidateQueries({ queryKey: queryKeys.sales.all() });
  };

  const { data: saleTags = [] } = useQuery({
    queryKey: queryKeys.sales.tags(),
    queryFn: fetchSaleTags,
    enabled: editingHeader,
    staleTime: 5 * 60 * 1000,
  });
  const updateOrderMutation = useMutation({
    mutationFn: () => updateSaleOrder(id, headerForm),
    onSuccess: () => {
      invalidate();
      setEditingHeader(false);
      setHeaderForm({});
    },
  });

  const confirmMutation = useMutation({ mutationFn: () => confirmSaleOrder(id), onSuccess: invalidate });
  const cancelMutation = useMutation({ mutationFn: () => cancelSaleOrder(id), onSuccess: invalidate });
  const lockMutation = useMutation({ mutationFn: () => lockSaleOrder(id), onSuccess: invalidate });
  const unlockMutation = useMutation({ mutationFn: () => unlockSaleOrder(id), onSuccess: invalidate });
  const resetToDraftMutation = useMutation({ mutationFn: () => resetSaleOrderToDraft(id), onSuccess: invalidate });
  const markLostMutation = useMutation({
    mutationFn: (data: SaleOrderMarkLostPayload) => markSaleOrderLost(id, data),
    onSuccess: () => { invalidate(); setMarkLostOpen(false); },
  });
  const restoreMutation = useMutation({ mutationFn: () => restoreSaleOrder(id), onSuccess: invalidate });

  const createInvoiceMutation = useMutation({
    mutationFn: () => createSaleOrderInvoice(id, invoiceForm),
    onSuccess: () => {
      invalidate();
      setInvoiceModalOpen(false);
    },
  });

  const addLineMutation = useMutation({
    mutationFn: () => {
      const resolvedProductId = variants.length === 1 ? variants[0].id : (lineForm.product_id ?? null);
      return addSaleOrderLine(id, { ...lineForm, product_id: resolvedProductId });
    },
    onSuccess: () => {
      invalidate();
      setAddingLine(false);
      setSelectedTemplateId("");
      setLineForm({ description: "", qty: "1", price_unit: "0", discount: "0", tax_ids: [] });
    },
  });

  const deleteLineMutation = useMutation({
    mutationFn: (lineId: string) => deleteSaleOrderLine(id, lineId),
    onSuccess: invalidate,
  });

  const updateLineMutation = useMutation({
    mutationFn: (lineId: string) => {
      const resolvedProductId =
        editSelectedTemplateId && editVariants.length === 1
          ? editVariants[0].id
          : (editForm.product_id ?? null);
      return updateSaleOrderLine(id, lineId, {
        product_id: resolvedProductId,
        description: editForm.description,
        qty: editForm.qty,
        price_unit: editForm.price_unit,
        discount: editForm.discount,
        tax_ids: editForm.tax_ids,
        changes_note: editForm.changes_note ?? null,
      });
    },
    onSuccess: () => {
      invalidate();
      setEditingLineId(null);
    },
  });

  function startEdit(line: { id: string; description: string; qty: string; price_unit: string; discount: string; tax_ids: string[]; changes_note?: string | null; product_id?: string | null }) {
    setEditingLineId(line.id);
    setEditForm({
      product_id: line.product_id ?? null,
      description: line.description,
      qty: cleanDecimalInput(line.qty, 6),
      price_unit: line.price_unit,
      discount: line.discount,
      tax_ids: line.tax_ids,
      changes_note: line.changes_note ?? null,
    });
    // The line only stores the variant id — look up which product template it
    // belongs to so the Product dropdown opens already pointing at it.
    setEditSelectedTemplateId("");
    if (line.product_id) {
      fetchProductVariant(line.product_id)
        .then((variant) => setEditSelectedTemplateId(variant.product_tmpl_id))
        .catch(() => {});
    }
  }

  function handleEditTemplateChange(templateId: string) {
    setEditSelectedTemplateId(templateId);
    const template = products.find((p) => p.id === templateId);
    setEditForm((prev) => ({
      ...prev,
      description: template?.name ?? prev.description,
      price_unit: template?.list_price ?? prev.price_unit,
      product_id: null,
    }));
  }

  const addScheduleLineMutation = useMutation({
    mutationFn: () => addSaleOrderInvoiceScheduleLine(id, scheduleLineForm),
    onSuccess: () => {
      invalidate();
      setAddingScheduleLine(false);
      setScheduleLineForm({ stage_id: "", stage_name: "", percentage: "" });
    },
  });

  const updateScheduleLineMutation = useMutation({
    mutationFn: (lineId: string) =>
      updateSaleOrderInvoiceScheduleLine(id, lineId, scheduleEditForm),
    onSuccess: () => {
      invalidate();
      setEditingScheduleLineId(null);
    },
  });

  const deleteScheduleLineMutation = useMutation({
    mutationFn: (lineId: string) => deleteSaleOrderInvoiceScheduleLine(id, lineId),
    onSuccess: invalidate,
  });

  function startScheduleEdit(line: { id: string; stage_id: string; stage_name: string; percentage: string }) {
    setEditingScheduleLineId(line.id);
    setScheduleEditForm({ stage_id: line.stage_id, stage_name: line.stage_name, percentage: line.percentage });
  }

  // The percentage is never typed in — it comes straight from Invoice
  // Schedule Config's own row for the chosen stage, the same figure the
  // company-wide ladder itself bills at. Picking a stage is what sets it;
  // there is nothing left for the form to ask for.
  function handleStageChange(setForm: (updater: (prev: SaleOrderInvoiceScheduleLineCreatePayload) => SaleOrderInvoiceScheduleLineCreatePayload) => void, stageId: string) {
    const stage = stages.find((s) => s.id === stageId);
    setForm((prev) => ({
      ...prev,
      stage_id: stageId,
      stage_name: stage?.name ?? "",
      percentage: stage?.percentage ?? "",
    }));
  }

  function startHeaderEdit() {
    if (!order) return;
    // Seed every field so a PATCH sends the full header — the API only touches
    // what it is given, and an unseeded field would silently keep its old value.
    setHeaderForm({
      partner_id: order.partner_id,
      date_order: order.date_order,
      validity_date: order.validity_date,
      currency: order.currency,
      note: order.note,
      salesperson_id: order.salesperson_id,
      study_sale: order.study_sale,
      probability: order.probability,
      additional_info: order.additional_info,
      client_reference: order.client_reference,
      payment_terms: order.payment_terms,
      tag_ids: order.tags.map((t) => t.id),
    });
    setEditingHeader(true);
  }

  function cancelHeaderEdit() {
    setEditingHeader(false);
    setHeaderForm({});
    updateOrderMutation.reset();
  }

  const handleViewPdf = async () => {
    if (!order || pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchSaleOrderPdf(id, true);
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener");
    } finally {
      setPdfLoading(false);
    }
  };

  if (isLoading) {
    return (
      <div className="flex flex-col h-full">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0 animate-pulse">
          <div className="flex flex-col gap-1.5">
            <div className="h-2.5 bg-muted rounded w-16" />
            <div className="h-4 bg-muted rounded w-40" />
          </div>
        </div>
        <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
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

  if (isError || !order) {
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
          <AlertCircle className="size-4 shrink-0" /> Order not found.
        </div>
      </div>
    );
  }

  const isEditable = (order.state === "draft" || order.state === "sent") && !order.is_locked;
  // Confirming or locking mid-edit must close the editor, not leave a form open
  // over a record the API will now refuse to update.
  const headerEditing = editingHeader && isEditable;

  return (
    <div className="flex flex-col h-full">
      {/* Sticky header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-3">
          <button
            onClick={() => router.back()}
            className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 transition-colors"
          >
            <ArrowLeft className="size-3.5" />
          </button>
          <div>
            <p className="text-[11px] text-muted-foreground">Sales</p>
            <div className="flex items-center gap-2">
              <h1 className="text-base font-semibold text-foreground leading-tight">
                {order.name ?? "Draft Quotation"}
              </h1>
              <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-medium", SALE_STATE_COLORS[order.state])}>
                {SALE_STATE_LABELS[order.state]}
              </span>
              {order.is_locked && (
                <span className="flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                  <Lock className="size-3" /> Locked
                </span>
              )}
              {order.state === "lost" && (
                <span className="text-xs text-muted-foreground" data-testid="lost-summary">
                  {order.lost_reason_name ?? "No reason recorded"}
                  {order.lost_at ? ` · ${order.lost_at.slice(0, 10)}` : ""}
                </span>
              )}
              {order.state === "sale" && order.won_at && (
                <span className="text-xs text-muted-foreground" data-testid="won-summary">
                  Won {order.won_at.slice(0, 10)}
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <PermissionGate appId="sales" action="update">
            {/* Sending moves the order draft → sent, which must not take the
                Confirm action away: a quotation stays confirmable until it is
                actually confirmed or cancelled, exactly as the API allows. */}
            {(order.state === "draft" || order.state === "sent") && (() => {
              const canConfirm = order.lines.length > 0 && parseFloat(order.amount_total) > 0;
              return (
                <div className="relative group">
                  <button
                    onClick={() => confirmMutation.mutate()}
                    disabled={!canConfirm || confirmMutation.isPending}
                    className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                  >
                    {confirmMutation.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <CheckCircle className="size-3.5" />}
                    {confirmMutation.isPending ? "Confirming…" : "Confirm"}
                  </button>
                  {!canConfirm && (
                    <div className="absolute right-0 top-full mt-1.5 z-10 hidden group-hover:block w-48 rounded-lg border border-border bg-card px-3 py-2 text-xs text-muted-foreground shadow-md">
                      {order.lines.length === 0
                        ? "Add at least one order line before confirming."
                        : "Order total must be greater than zero."}
                    </div>
                  )}
                </div>
              );
            })()}
            {(order.state === "draft" || order.state === "sent") && (
              <button
                onClick={() => setSendPanelOpen(true)}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                <Mail className="size-3.5" />
                Send by Email
              </button>
            )}
            {/* Lost is an outcome, not a cancellation: it needs a reason, and
                only an open quotation can take one (decision 19). */}
            {(order.state === "draft" || order.state === "sent") && (
              <button
                onClick={() => setMarkLostOpen(true)}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
              >
                <ThumbsDown className="size-3.5" />
                Mark Lost
              </button>
            )}
            {order.state === "sale" && !order.is_locked && (
              <button
                onClick={() => lockMutation.mutate()}
                disabled={lockMutation.isPending}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {lockMutation.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Lock className="size-3.5" />}
                Lock
              </button>
            )}
            {order.state === "sale" && order.is_locked && (
              <button
                onClick={() => unlockMutation.mutate()}
                disabled={unlockMutation.isPending}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {unlockMutation.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Unlock className="size-3.5" />}
                Unlock
              </button>
            )}
            {(order.state === "draft" || order.state === "sent" || (order.state === "sale" && !order.invoice_id && !order.is_locked)) && (
              <button
                onClick={() => cancelMutation.mutate()}
                disabled={cancelMutation.isPending}
                className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
              >
                {cancelMutation.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <XCircle className="size-3.5" />}
                Cancel
              </button>
            )}
            {(order.state === "sale" || order.state === "cancel") && !order.invoice_id && !order.is_locked && (
              <button
                onClick={() => resetToDraftMutation.mutate()}
                disabled={resetToDraftMutation.isPending}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {resetToDraftMutation.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <RotateCcw className="size-3.5" />}
                {resetToDraftMutation.isPending ? "Resetting…" : "Set to Draft"}
              </button>
            )}
          </PermissionGate>
          {/* A manager's call (decision N2): back to the state it was lost from. */}
          {order.state === "lost" && (
            <PermissionGate appId="sales" action="restore">
              <button
                onClick={() => restoreMutation.mutate()}
                disabled={restoreMutation.isPending}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {restoreMutation.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <RotateCw className="size-3.5" />}
                {restoreMutation.isPending
                  ? "Restoring…"
                  : `Restore to ${SALE_STATE_LABELS[order.lost_from_state ?? "sent"]}`}
              </button>
            </PermissionGate>
          )}
          <button
            onClick={handleViewPdf}
            disabled={pdfLoading}
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
          >
            {pdfLoading ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
            {pdfLoading ? "Generating…" : "Print"}
          </button>
        </div>
      </div>

      {/* Scrollable body */}
      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">

        {(confirmMutation.error ?? restoreMutation.error ?? updateLineMutation.error ?? deleteLineMutation.error) && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {(confirmMutation.error ?? restoreMutation.error ?? updateLineMutation.error ?? deleteLineMutation.error)?.message}
          </div>
        )}

        {/* Order Info */}
        <div className="rounded-xl border border-border bg-card">
          <div className="flex items-center justify-between px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
            <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Order Details</h2>
            {isEditable && !headerEditing && (
              <PermissionGate appId="sales" action="update">
                <button
                  onClick={startHeaderEdit}
                  className="flex items-center gap-1.5 rounded-lg bg-primary/10 px-3 py-1.5 text-xs font-medium text-primary hover:bg-primary/20 transition-colors"
                >
                  <Pencil className="size-3.5" />
                  Edit
                </button>
              </PermissionGate>
            )}
            {headerEditing && (
              <div className="flex items-center gap-2">
                <button
                  onClick={cancelHeaderEdit}
                  className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={() => updateOrderMutation.mutate()}
                  disabled={
                    !headerForm.partner_id ||
                    !headerForm.date_order ||
                    datesOutOfOrder(headerForm.date_order, headerForm.validity_date) ||
                    updateOrderMutation.isPending
                  }
                  className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                >
                  {updateOrderMutation.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Check className="size-3.5" />}
                  {updateOrderMutation.isPending ? "Saving…" : "Save"}
                </button>
              </div>
            )}
          </div>

          <div className="px-4">
            {updateOrderMutation.error && (
              <div className="mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                <AlertCircle className="size-3.5 shrink-0" />
                {updateOrderMutation.error.message}
              </div>
            )}

            {headerEditing ? (
              <div className="py-4 flex flex-col gap-4">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="flex flex-col gap-1">
                    <label className="text-xs font-medium text-muted-foreground">
                      Customer <span className="text-destructive">*</span>
                    </label>
                    <select
                      value={headerForm.partner_id ?? ""}
                      onChange={(e) => setHeaderForm({ ...headerForm, partner_id: e.target.value })}
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
                    >
                      {/* Keeps the current customer selectable while the list loads */}
                      <option value={order.partner_id}>{order.partner_name}</option>
                      {partners
                        .filter((p) => p.id !== order.partner_id)
                        .map((p) => (
                          <option key={p.id} value={p.id}>{p.name}</option>
                        ))}
                    </select>
                  </div>
                  <div className="flex flex-col gap-1">
                    <label className="text-xs font-medium text-muted-foreground">
                      Order Date <span className="text-destructive">*</span>
                    </label>
                    <input
                      type="date"
                      value={headerForm.date_order ?? ""}
                      onChange={(e) => setHeaderForm({ ...headerForm, date_order: e.target.value })}
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                  </div>
                  <div className="flex flex-col gap-1">
                    <label className="text-xs font-medium text-muted-foreground">Expiration</label>
                    <input
                      type="date"
                      value={headerForm.validity_date ?? ""}
                      min={headerForm.date_order ?? undefined}
                      onChange={(e) => setHeaderForm({ ...headerForm, validity_date: e.target.value || null })}
                      className={cn(
                        "rounded-lg border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1",
                        datesOutOfOrder(headerForm.date_order, headerForm.validity_date)
                          ? "border-destructive/50 focus:ring-destructive"
                          : "border-border focus:ring-primary",
                      )}
                    />
                    {datesOutOfOrder(headerForm.date_order, headerForm.validity_date) && (
                      <p className="text-xs text-destructive">
                        Expiration cannot be earlier than the order date.
                      </p>
                    )}
                  </div>
                  <div className="flex flex-col gap-1">
                    <label className="text-xs font-medium text-muted-foreground">Currency</label>
                    <input
                      type="text"
                      value={headerForm.currency ?? ""}
                      onChange={(e) => setHeaderForm({ ...headerForm, currency: e.target.value })}
                      placeholder="e.g. USD"
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                  </div>
                  <div className="flex flex-col gap-1">
                    <label className="text-xs font-medium text-muted-foreground">Probability %</label>
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="1"
                      value={headerForm.probability ?? ""}
                      onChange={(e) => setHeaderForm({ ...headerForm, probability: e.target.value || null })}
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                    <p className="text-xs text-muted-foreground">
                      Set by the status (Quotation 50, Sent 70) unless you overtype it.
                    </p>
                  </div>
                  <div className="flex flex-col gap-1">
                    <label className="text-xs font-medium text-muted-foreground">Customer Reference</label>
                    <input
                      type="text"
                      maxLength={64}
                      value={headerForm.client_reference ?? ""}
                      onChange={(e) => setHeaderForm({ ...headerForm, client_reference: e.target.value || null })}
                      placeholder="Their PO or reference"
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                  </div>
                  <div className="flex flex-col gap-1">
                    <label className="text-xs font-medium text-muted-foreground">Payment Terms (days)</label>
                    <input
                      type="number"
                      min="0"
                      step="1"
                      value={headerForm.payment_terms ?? ""}
                      onChange={(e) =>
                        setHeaderForm({
                          ...headerForm,
                          payment_terms: e.target.value === "" ? null : Number(e.target.value),
                        })
                      }
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                  </div>
                </div>
                <label className="flex items-start gap-2.5 rounded-lg border border-border bg-muted/10 px-3 py-2.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={headerForm.study_sale ?? false}
                    onChange={(e) => setHeaderForm({ ...headerForm, study_sale: e.target.checked })}
                    className="mt-0.5 size-3.5 accent-primary shrink-0"
                  />
                  <span className="flex flex-col gap-0.5">
                    <span className="text-sm font-medium text-foreground">Study Sale</span>
                    <span className="text-xs text-muted-foreground">
                      This order originates a Projects study. Enabling it adds an
                      Invoice Schedule tab, and a stage-by-stage schedule becomes
                      required before the order can be confirmed.
                    </span>
                  </span>
                </label>
                <div className="flex flex-col gap-1">
                  <label className="text-xs font-medium text-muted-foreground">Notes</label>
                  <RichTextEditor
                    value={headerForm.note ?? ""}
                    onChange={(html) => setHeaderForm({ ...headerForm, note: isRichTextEmpty(html) ? null : html })}
                    placeholder="Internal notes or terms…"
                  />
                </div>
                <div className="flex flex-col gap-1">
                  <label className="text-xs font-medium text-muted-foreground">Additional Quote Info</label>
                  <textarea
                    value={headerForm.additional_info ?? ""}
                    onChange={(e) => setHeaderForm({ ...headerForm, additional_info: e.target.value || null })}
                    placeholder="Anything the customer should know that the lines don't say…"
                    rows={3}
                    className="w-full resize-none rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                </div>
                <div className="flex flex-col gap-1.5">
                  <label className="text-xs font-medium text-muted-foreground">Tags</label>
                  {saleTags.length === 0 ? (
                    <p className="text-xs text-muted-foreground">
                      No tags yet — a Sales Manager adds them under Sales → Configuration → Tags.
                    </p>
                  ) : (
                    <div className="flex flex-wrap gap-1.5">
                      {saleTags.map((tag) => {
                        const on = (headerForm.tag_ids ?? []).includes(tag.id);
                        return (
                          <button
                            key={tag.id}
                            type="button"
                            aria-pressed={on}
                            onClick={() =>
                              setHeaderForm({
                                ...headerForm,
                                tag_ids: on
                                  ? (headerForm.tag_ids ?? []).filter((x) => x !== tag.id)
                                  : [...(headerForm.tag_ids ?? []), tag.id],
                              })
                            }
                            className={cn(
                              "rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors",
                              on ? "border-primary bg-primary/10 text-primary" : "border-border text-muted-foreground hover:text-foreground",
                            )}
                            style={on && tag.color ? { borderColor: tag.color, color: tag.color } : undefined}
                          >
                            {tag.name}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <div className="py-4 grid grid-cols-2 sm:grid-cols-4 gap-4">
                <div className="flex flex-col gap-0.5">
                  <p className="text-xs font-medium text-muted-foreground">Customer</p>
                  <p className="text-sm text-foreground">{order.partner_name}</p>
                </div>
                <div className="flex flex-col gap-0.5">
                  <p className="text-xs font-medium text-muted-foreground">Order Date</p>
                  <p className="text-sm text-foreground">{order.date_order}</p>
                </div>
                <div className="flex flex-col gap-0.5">
                  <p className="text-xs font-medium text-muted-foreground">Expiration</p>
                  <p className="text-sm text-foreground">{order.validity_date ?? "—"}</p>
                </div>
                <div className="flex flex-col gap-0.5">
                  <p className="text-xs font-medium text-muted-foreground">Currency</p>
                  <p className="text-sm text-foreground">{order.currency}</p>
                </div>
                <div className="flex flex-col gap-0.5">
                  <p className="text-xs font-medium text-muted-foreground">Study Sale</p>
                  <p className="text-sm text-foreground">{order.study_sale ? "Yes" : "No"}</p>
                </div>
                <div className="flex flex-col gap-0.5">
                  <p className="text-xs font-medium text-muted-foreground">Probability</p>
                  <p className="text-sm text-foreground">{formatProbability(order.probability)}</p>
                </div>
                {order.won_at && order.state === "sale" && (
                  <div className="flex flex-col gap-0.5">
                    <p className="text-xs font-medium text-muted-foreground">Won on</p>
                    <p className="text-sm text-foreground">{order.won_at.slice(0, 10)}</p>
                  </div>
                )}
                {order.state === "lost" && (
                  <>
                    <div className="flex flex-col gap-0.5">
                      <p className="text-xs font-medium text-muted-foreground">Lost on</p>
                      <p className="text-sm text-foreground">{order.lost_at?.slice(0, 10) ?? "—"}</p>
                    </div>
                    <div className="flex flex-col gap-0.5">
                      <p className="text-xs font-medium text-muted-foreground">Lost reason</p>
                      <p className="text-sm text-foreground">{order.lost_reason_name ?? "—"}</p>
                    </div>
                  </>
                )}
                {order.tags.length > 0 && (
                  <div className="flex flex-col gap-1 col-span-2">
                    <p className="text-xs font-medium text-muted-foreground">Tags</p>
                    <div className="flex flex-wrap gap-1.5">
                      {order.tags.map((tag) => (
                        <span
                          key={tag.id}
                          className="rounded-full border border-border px-2.5 py-0.5 text-xs font-medium text-foreground"
                          style={tag.color ? { borderColor: tag.color + "66", color: tag.color } : undefined}
                        >
                          {tag.name}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Tabs */}
        <div className="flex items-center gap-1 border-b border-border" role="tablist">
          {([
            { key: "detail", label: "Detail" },
            // Before "Other Information", and only once there is a schedule
            // to show — an ordinary order has nothing to put in it.
            ...(order.study_sale
              ? [{ key: "invoice_schedule", label: "Invoice Schedule" } as const]
              : []),
            { key: "other", label: "Other Information" },
          ] as const).map((tab) => (
            <button
              key={tab.key}
              role="tab"
              aria-selected={activeTab === tab.key}
              onClick={() => setActiveTab(tab.key)}
              className={cn(
                "-mb-px border-b-2 px-4 py-2 text-xs font-medium transition-colors",
                activeTab === tab.key
                  ? "border-primary text-primary"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {activeTab === "detail" && (
        <>
        {/* Order Lines */}
        <div className="rounded-xl border border-border bg-card">
          <div className="flex items-center justify-between px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
            <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Order Lines</h2>
            {isEditable && (
              <PermissionGate appId="sales" action="update">
                <button
                  onClick={() => setAddingLine(true)}
                  className="flex items-center gap-1.5 rounded-lg bg-primary/10 px-3 py-1.5 text-xs font-medium text-primary hover:bg-primary/20 transition-colors"
                >
                  <Plus className="size-3.5" />
                  Add Line
                </button>
              </PermissionGate>
            )}
          </div>

          {addingLine && (
            <div className="flex flex-wrap items-end gap-3 border-b border-border bg-primary/5 px-4 py-3">
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Product</label>
                <select
                  value={selectedTemplateId}
                  onChange={(e) => handleTemplateChange(e.target.value)}
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
                >
                  <option value="">— select product —</option>
                  {products.map((p) => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                </select>
              </div>

              {selectedTemplateId && variants.length > 1 && (
                <div className="flex flex-col gap-1">
                  <label className="text-xs font-medium text-muted-foreground">Variant</label>
                  <select
                    value={lineForm.product_id ?? ""}
                    onChange={(e) => setLineForm({ ...lineForm, product_id: e.target.value || null })}
                    className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
                  >
                    <option value="">— select variant —</option>
                    {variants.map((v) => (
                      <option key={v.id} value={v.id}>{v.display_name}</option>
                    ))}
                  </select>
                </div>
              )}

              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Description</label>
                <button
                  type="button"
                  onClick={() => openDescriptionEditor("add")}
                  title={richTextToPlain(lineForm.description) || "Edit description"}
                  aria-label="Edit description"
                  className="flex w-56 items-center gap-1.5 rounded-lg border border-border bg-background px-3 py-2 text-left text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                >
                  <span className={cn("min-w-0 flex-1 truncate", richTextToPlain(lineForm.description) ? "text-foreground" : "text-muted-foreground")}>
                    {richTextToPlain(lineForm.description) || "Product or service"}
                  </span>
                  <Pencil className="size-3.5 shrink-0 text-muted-foreground" />
                </button>
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">
                  Qty <span className="text-destructive">*</span>
                </label>
                <input
                  type="number"
                  min="0"
                  step="any"
                  className={cn(
                    "w-20 rounded-lg border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1",
                    isPositive(lineForm.qty)
                      ? "border-border focus:ring-primary"
                      : "border-destructive/50 focus:ring-destructive",
                  )}
                  value={lineForm.qty}
                  onChange={(e) => setLineForm({ ...lineForm, qty: e.target.value })}
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">
                  Unit Price <span className="text-destructive">*</span>
                </label>
                <input
                  type="number"
                  min="0"
                  step="any"
                  className={cn(
                    "w-28 rounded-lg border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1",
                    isPositive(lineForm.price_unit)
                      ? "border-border focus:ring-primary"
                      : "border-destructive/50 focus:ring-destructive",
                  )}
                  value={lineForm.price_unit}
                  onChange={(e) => setLineForm({ ...lineForm, price_unit: e.target.value })}
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Discount %</label>
                <input
                  type="number"
                  min="0"
                  max="100"
                  step="any"
                  className={cn(
                    "w-20 rounded-lg border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1",
                    isValidDiscount(lineForm.discount)
                      ? "border-border focus:ring-primary"
                      : "border-destructive/50 focus:ring-destructive",
                  )}
                  value={lineForm.discount}
                  onChange={(e) => setLineForm({ ...lineForm, discount: e.target.value })}
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Taxes</label>
                <TaxSelect
                  options={saleTaxes}
                  value={lineForm.tax_ids ?? []}
                  onChange={(ids) => setLineForm({ ...lineForm, tax_ids: ids })}
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Changes note</label>
                <input
                  className="w-44 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                  placeholder="What changed on this line"
                  maxLength={2000}
                  value={lineForm.changes_note ?? ""}
                  onChange={(e) => setLineForm({ ...lineForm, changes_note: e.target.value || null })}
                />
              </div>
              <button
                disabled={isRichTextEmpty(lineForm.description) || !lineHasValue(lineForm) || addLineMutation.isPending}
                onClick={() => addLineMutation.mutate()}
                className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
              >
                {addLineMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                {addLineMutation.isPending ? "Adding…" : "Add"}
              </button>
              <button
                onClick={() => { setAddingLine(false); setSelectedTemplateId(""); }}
                className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
              >
                Cancel
              </button>

              {lineValueError(lineForm) && (
                <p className="w-full text-xs text-destructive">{lineValueError(lineForm)}</p>
              )}
              {addLineMutation.error && (
                <p className="w-full text-xs text-destructive">{addLineMutation.error.message}</p>
              )}
            </div>
          )}

          {order.lines.length === 0 ? (
            <p className="px-4 py-6 text-sm text-muted-foreground">No order lines. Add a line to get started.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/10">
                    <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Description</th>
                    <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Qty</th>
                    <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Unit Price</th>
                    <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Discount</th>
                    <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Taxes</th>
                    <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Subtotal</th>
                    {isEditable && <th className="px-4 py-2.5" />}
                  </tr>
                </thead>
                <tbody>
                  {order.lines.map((line) => {
                    const isEditing = editingLineId === line.id;
                    const cellInput = "w-full rounded border border-border bg-background px-2 py-1 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary";
                    return (
                      <tr key={line.id} className={cn("border-b border-border last:border-0 transition-colors", isEditing ? "bg-primary/5" : "hover:bg-muted/20")}>
                        <td className="px-4 py-2">
                          {isEditing ? (
                            <div className="flex flex-col gap-1">
                              <select
                                value={editSelectedTemplateId}
                                onChange={(e) => handleEditTemplateChange(e.target.value)}
                                aria-label="Product"
                                className={cn(cellInput, "cursor-pointer")}
                              >
                                <option value="">— no product —</option>
                                {products.map((p) => (
                                  <option key={p.id} value={p.id}>{p.name}</option>
                                ))}
                              </select>
                              {editSelectedTemplateId && editVariants.length > 1 && (
                                <select
                                  value={editForm.product_id ?? ""}
                                  onChange={(e) => setEditForm({ ...editForm, product_id: e.target.value || null })}
                                  aria-label="Variant"
                                  className={cn(cellInput, "cursor-pointer")}
                                >
                                  <option value="">— select variant —</option>
                                  {editVariants.map((v) => (
                                    <option key={v.id} value={v.id}>{v.display_name}</option>
                                  ))}
                                </select>
                              )}
                              <button
                                type="button"
                                autoFocus
                                onClick={() => openDescriptionEditor("edit")}
                                title={richTextToPlain(editForm.description) || "Edit description"}
                                aria-label="Edit description"
                                className={cn(cellInput, "flex items-center gap-1.5 text-left")}
                              >
                                <span className={cn("min-w-0 flex-1 truncate", richTextToPlain(editForm.description) ? "text-foreground" : "text-muted-foreground")}>
                                  {richTextToPlain(editForm.description) || "Click to edit"}
                                </span>
                                <Pencil className="size-3.5 shrink-0 text-muted-foreground" />
                              </button>
                              <input
                                className={cn(cellInput, "text-xs")}
                                placeholder="Changes note (optional)"
                                aria-label="Changes note"
                                maxLength={2000}
                                value={editForm.changes_note ?? ""}
                                onChange={(e) => setEditForm({ ...editForm, changes_note: e.target.value || null })}
                              />
                            </div>
                          ) : (
                            <div className="flex flex-col gap-1">
                              <div className="group relative max-h-40 min-w-0 overflow-y-auto rounded">
                                <RichTextView
                                  html={line.description}
                                  className="text-foreground"
                                  emptyFallback={<span className="text-muted-foreground">—</span>}
                                />
                                {!isRichTextEmpty(line.description) && (
                                  <button
                                    type="button"
                                    onClick={() => setViewDescHtml(line.description)}
                                    title="Open full width"
                                    aria-label="Open full width"
                                    className="absolute right-0 top-0 rounded bg-card/90 p-1 text-muted-foreground opacity-0 transition-opacity hover:text-foreground group-hover:opacity-100"
                                  >
                                    <Maximize2 className="size-3.5" />
                                  </button>
                                )}
                              </div>
                              {line.changes_note && (
                                <span className="text-xs text-muted-foreground">Changes: {line.changes_note}</span>
                              )}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-2 text-right">
                          {isEditing ? (
                            <input
                              type="number"
                              min="0"
                              step="any"
                              title="Quantity must be greater than zero."
                              className={cn(
                                cellInput,
                                "w-20 text-right",
                                !isPositive(editForm.qty) && "border-destructive/60 focus:ring-destructive",
                              )}
                              value={editForm.qty}
                              onChange={(e) => setEditForm({ ...editForm, qty: e.target.value })}
                            />
                          ) : (
                            <span className="text-muted-foreground font-mono tabular-nums">{formatQuantity(line.qty)}</span>
                          )}
                        </td>
                        <td className="px-4 py-2 text-right">
                          {isEditing ? (
                            <input
                              type="number"
                              min="0"
                              step="any"
                              title="Unit price must be greater than zero."
                              className={cn(
                                cellInput,
                                "w-28 text-right",
                                !isPositive(editForm.price_unit) && "border-destructive/60 focus:ring-destructive",
                              )}
                              value={editForm.price_unit}
                              onChange={(e) => setEditForm({ ...editForm, price_unit: e.target.value })}
                            />
                          ) : (
                            <span className="text-muted-foreground font-mono tabular-nums">
                              {formatCurrency(line.price_unit, order.currency, decimalAccuracy)}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-2 text-right">
                          {isEditing ? (
                            <input
                              type="number"
                              min="0"
                              max="100"
                              step="any"
                              title="Discount must be between 0 and 100 percent."
                              className={cn(
                                cellInput,
                                "w-20 text-right",
                                !isValidDiscount(editForm.discount) && "border-destructive/60 focus:ring-destructive",
                              )}
                              value={editForm.discount}
                              onChange={(e) => setEditForm({ ...editForm, discount: e.target.value })}
                            />
                          ) : (
                            <span className="text-muted-foreground">
                              {parseFloat(line.discount) > 0 ? `${line.discount}%` : "—"}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-2 text-right text-xs text-muted-foreground">
                          {isEditing ? (
                            <div className="flex justify-end">
                              <TaxSelect
                                options={saleTaxes}
                                value={editForm.tax_ids}
                                onChange={(ids) => setEditForm({ ...editForm, tax_ids: ids })}
                              />
                            </div>
                          ) : (
                            line.taxes.length > 0 ? line.taxes.map((t) => t.name).join(", ") : "—"
                          )}
                        </td>
                        <td className={cn(
                          "px-4 py-3 text-right font-mono tabular-nums font-medium",
                          isEditing && !lineHasValue(editForm) ? "text-destructive" : "text-foreground",
                        )}>
                          {isEditing
                            ? (() => {
                                // Live preview: a line editing down to zero shows it
                                // here in red before the save is attempted.
                                const preview = lineSubtotal(editForm.qty, editForm.price_unit, editForm.discount);
                                return Number.isFinite(preview)
                                  ? formatCurrency(String(preview), order.currency, decimalAccuracy)
                                  : "—";
                              })()
                            : formatCurrency(line.price_subtotal, order.currency, decimalAccuracy)}
                        </td>
                        {isEditable && (
                          <td className="px-4 py-2 text-right">
                            <PermissionGate appId="sales" action="update">
                              {isEditing ? (
                                <div className="flex items-center justify-end gap-1">
                                  <button
                                    onClick={() => updateLineMutation.mutate(line.id)}
                                    disabled={isRichTextEmpty(editForm.description) || !lineHasValue(editForm) || updateLineMutation.isPending}
                                    title={lineValueError(editForm) ?? undefined}
                                    className="rounded p-1 text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-950 disabled:opacity-40 transition-colors"
                                  >
                                    {updateLineMutation.isPending ? <Loader2 className="size-4 animate-spin" /> : <Check className="size-4" />}
                                  </button>
                                  <button
                                    onClick={() => setEditingLineId(null)}
                                    className="rounded p-1 text-muted-foreground hover:text-foreground transition-colors"
                                  >
                                    <X className="size-4" />
                                  </button>
                                </div>
                              ) : (
                                <div className="flex items-center justify-end gap-1">
                                  <button
                                    onClick={() => startEdit({ ...line, tax_ids: line.taxes.map((t) => t.id) })}
                                    className="rounded p-1 text-muted-foreground hover:text-primary transition-colors"
                                  >
                                    <Pencil className="size-4" />
                                  </button>
                                  <button
                                    onClick={() => deleteLineMutation.mutate(line.id)}
                                    disabled={deleteLineMutation.isPending}
                                    className="rounded p-1 text-muted-foreground hover:text-destructive disabled:opacity-40 transition-colors"
                                  >
                                    <Trash2 className="size-4" />
                                  </button>
                                </div>
                              )}
                            </PermissionGate>
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* Totals */}
          <div className="flex justify-end border-t border-border px-4 py-4">
            <div className="flex flex-col gap-1.5 text-sm min-w-[200px]">
              <div className="flex justify-between gap-16">
                <span className="text-muted-foreground">Untaxed</span>
                <span className="font-mono tabular-nums text-foreground">
                  {formatCurrency(order.amount_untaxed, order.currency, decimalAccuracy)}
                </span>
              </div>
              <div className="flex justify-between gap-16">
                <span className="text-muted-foreground">Taxes</span>
                <span className="font-mono tabular-nums text-foreground">
                  {formatCurrency(order.amount_tax, order.currency, decimalAccuracy)}
                </span>
              </div>
              <div className="flex justify-between gap-16 border-t border-border pt-1.5">
                <span className="font-semibold text-foreground">Total</span>
                <span className="font-mono tabular-nums font-bold text-foreground">
                  {formatCurrency(order.amount_total, order.currency, decimalAccuracy)}
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Invoice */}
        {order.state === "sale" && (
          <div className="rounded-xl border border-border bg-card">
            <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
              <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Invoice</h2>
            </div>
            <div className="px-4 py-4">
              {order.invoice_id ? (
                <button
                  onClick={() => router.push(`/accounting/invoices/${order.invoice_id}`)}
                  className="flex items-center gap-3 rounded-lg border border-border bg-card hover:bg-muted/30 px-4 py-3 transition-colors w-full text-left group"
                >
                  <div className="flex items-center justify-center size-9 rounded-lg bg-primary/10 text-primary shrink-0">
                    <Receipt className="size-4" />
                  </div>
                  <div className="flex-1">
                    <p className="text-xs text-muted-foreground">Customer Invoice</p>
                    <p className="text-sm font-semibold text-foreground">{order.invoice_number ?? "Draft"}</p>
                  </div>
                  <ExternalLink className="size-3.5 text-muted-foreground group-hover:text-primary transition-colors" />
                </button>
              ) : (
                <PermissionGate appId="sales" action="update">
                  <button
                    onClick={() => setInvoiceModalOpen(true)}
                    className="flex items-center gap-2 rounded-lg border border-dashed border-border px-4 py-3 text-sm text-muted-foreground hover:border-primary hover:text-primary transition-colors w-full"
                  >
                    <FileText className="size-4" />
                    Create Invoice
                  </button>
                </PermissionGate>
              )}
            </div>
          </div>
        )}

        {/* Notes — hidden while editing, where the header card owns the field */}
        {!isRichTextEmpty(order.note) && !headerEditing && (
          <SectionCard title="Notes">
            <div className="py-4">
              <RichTextEditor value={order.note ?? ""} onChange={() => {}} readOnly />
            </div>
          </SectionCard>
        )}
        </>
        )}

        {activeTab === "invoice_schedule" && (
          <div className="rounded-xl border border-border bg-card">
            <div className="flex items-center justify-between px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
              <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Invoice Schedule</h2>
              {isEditable && (
                <PermissionGate appId="sales" action="update">
                  <button
                    onClick={() => setAddingScheduleLine(true)}
                    className="flex items-center gap-1.5 rounded-lg bg-primary/10 px-3 py-1.5 text-xs font-medium text-primary hover:bg-primary/20 transition-colors"
                  >
                    <Plus className="size-3.5" />
                    Add Stage
                  </button>
                </PermissionGate>
              )}
            </div>

            {(addScheduleLineMutation.error ?? updateScheduleLineMutation.error ?? deleteScheduleLineMutation.error) && (
              <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                <AlertCircle className="size-3.5 shrink-0" />
                {(addScheduleLineMutation.error ?? updateScheduleLineMutation.error ?? deleteScheduleLineMutation.error)?.message}
              </div>
            )}

            {addingScheduleLine && (
              <div className="flex flex-wrap items-end gap-3 border-b border-border bg-primary/5 px-4 py-3">
                <div className="flex flex-col gap-1">
                  <label className="text-xs font-medium text-muted-foreground">
                    Stage <span className="text-destructive">*</span>
                  </label>
                  <select
                    value={scheduleLineForm.stage_id}
                    onChange={(e) => handleStageChange(setScheduleLineForm, e.target.value)}
                    className="min-w-[200px] rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
                  >
                    <option value="">— select stage —</option>
                    {stages
                      // Already on the order: picking it again would silently
                      // duplicate a stage instead of adding a new one.
                      .filter((s) => !order.invoice_schedule_lines.some((l) => l.stage_id === s.id))
                      .map((s) => (
                        <option key={s.id} value={s.id}>{s.name} ({s.percentage}%)</option>
                      ))}
                  </select>
                </div>
                <div className="flex flex-col gap-1">
                  <label className="text-xs font-medium text-muted-foreground">Percentage</label>
                  <div className="flex h-[38px] w-20 items-center justify-center rounded-lg border border-border bg-muted/30 px-3 text-sm font-mono tabular-nums text-foreground">
                    {scheduleLineForm.stage_id ? `${scheduleLineForm.percentage}%` : "—"}
                  </div>
                </div>
                <button
                  disabled={
                    !scheduleLineForm.stage_id ||
                    !isValidPercentage(scheduleLineForm.percentage) ||
                    scheduleTotal(order.invoice_schedule_lines) + (parseFloat(scheduleLineForm.percentage) || 0) > 100 ||
                    addScheduleLineMutation.isPending
                  }
                  onClick={() => addScheduleLineMutation.mutate()}
                  className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                >
                  {addScheduleLineMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                  {addScheduleLineMutation.isPending ? "Adding…" : "Add"}
                </button>
                <button
                  onClick={() => { setAddingScheduleLine(false); setScheduleLineForm({ stage_id: "", stage_name: "", percentage: "" }); }}
                  className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
                >
                  Cancel
                </button>
                {scheduleLineForm.stage_id &&
                  isValidPercentage(scheduleLineForm.percentage) &&
                  scheduleTotal(order.invoice_schedule_lines) + (parseFloat(scheduleLineForm.percentage) || 0) > 100 && (
                    <p className="w-full text-xs text-destructive">
                      That would total more than 100%. Reduce this line or another one first.
                    </p>
                  )}
              </div>
            )}

            {order.invoice_schedule_lines.length === 0 ? (
              <p className="px-4 py-6 text-sm text-muted-foreground">
                No stages yet. Add at least one before this order can be confirmed.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border bg-muted/10">
                      <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Stage</th>
                      <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Percentage</th>
                      {isEditable && <th className="px-4 py-2.5" />}
                    </tr>
                  </thead>
                  <tbody>
                    {order.invoice_schedule_lines.map((line) => {
                      const isEditing = editingScheduleLineId === line.id;
                      return (
                        <tr key={line.id} className={cn("border-b border-border last:border-0 transition-colors", isEditing ? "bg-primary/5" : "hover:bg-muted/20")}>
                          <td className="px-4 py-2">
                            {isEditing ? (
                              <select
                                autoFocus
                                value={scheduleEditForm.stage_id}
                                onChange={(e) => handleStageChange(setScheduleEditForm, e.target.value)}
                                className="w-full rounded border border-border bg-background px-2 py-1 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                              >
                                {/* Keeps the current stage selectable even if it has
                                    since been retired from configuration. */}
                                {!stages.some((s) => s.id === line.stage_id) && (
                                  <option value={line.stage_id}>{line.stage_name}</option>
                                )}
                                {stages
                                  .filter(
                                    (s) =>
                                      s.id === line.stage_id ||
                                      !order.invoice_schedule_lines.some((l) => l.stage_id === s.id),
                                  )
                                  .map((s) => (
                                    <option key={s.id} value={s.id}>{s.name} ({s.percentage}%)</option>
                                  ))}
                              </select>
                            ) : (
                              <span className="text-foreground">{line.stage_name}</span>
                            )}
                          </td>
                          <td className="px-4 py-2 text-right">
                            {isEditing ? (
                              <span className="font-mono tabular-nums text-muted-foreground">
                                {scheduleEditForm.percentage ? `${scheduleEditForm.percentage}%` : "—"}
                              </span>
                            ) : (
                              <span className="text-muted-foreground font-mono tabular-nums">{line.percentage}%</span>
                            )}
                          </td>
                          {isEditable && (
                            <td className="px-4 py-2 text-right">
                              <PermissionGate appId="sales" action="update">
                                {isEditing ? (
                                  <div className="flex items-center justify-end gap-1">
                                    <button
                                      onClick={() => updateScheduleLineMutation.mutate(line.id)}
                                      disabled={
                                        !scheduleEditForm.stage_id ||
                                        !isValidPercentage(scheduleEditForm.percentage) ||
                                        scheduleTotal(order.invoice_schedule_lines, line.id) + (parseFloat(scheduleEditForm.percentage) || 0) > 100 ||
                                        updateScheduleLineMutation.isPending
                                      }
                                      className="rounded p-1 text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-950 disabled:opacity-40 transition-colors"
                                    >
                                      {updateScheduleLineMutation.isPending ? <Loader2 className="size-4 animate-spin" /> : <Check className="size-4" />}
                                    </button>
                                    <button
                                      onClick={() => setEditingScheduleLineId(null)}
                                      className="rounded p-1 text-muted-foreground hover:text-foreground transition-colors"
                                    >
                                      <X className="size-4" />
                                    </button>
                                  </div>
                                ) : (
                                  <div className="flex items-center justify-end gap-1">
                                    <button
                                      onClick={() => startScheduleEdit(line)}
                                      className="rounded p-1 text-muted-foreground hover:text-primary transition-colors"
                                    >
                                      <Pencil className="size-4" />
                                    </button>
                                    <button
                                      onClick={() => deleteScheduleLineMutation.mutate(line.id)}
                                      disabled={deleteScheduleLineMutation.isPending}
                                      className="rounded p-1 text-muted-foreground hover:text-destructive disabled:opacity-40 transition-colors"
                                    >
                                      <Trash2 className="size-4" />
                                    </button>
                                  </div>
                                )}
                              </PermissionGate>
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {/* Total */}
            <div className="flex justify-end border-t border-border px-4 py-4">
              <div className="flex flex-col gap-1.5 text-sm min-w-[200px]">
                <div className={cn(
                  "flex justify-between gap-16",
                  scheduleTotal(order.invoice_schedule_lines) === 100
                    ? "text-foreground"
                    : "text-amber-600 dark:text-amber-400",
                )}>
                  <span className="font-semibold">Total</span>
                  <span className="font-mono tabular-nums font-bold">
                    {scheduleTotal(order.invoice_schedule_lines)}%
                  </span>
                </div>
                {scheduleTotal(order.invoice_schedule_lines) !== 100 && (
                  <p className="text-xs text-muted-foreground">
                    {scheduleTotal(order.invoice_schedule_lines) < 100
                      ? "Not yet 100% — part of the study would go unbilled."
                      : "Over 100% — the study would be over-billed."}
                  </p>
                )}
              </div>
            </div>
          </div>
        )}

        {activeTab === "other" && (
          <SectionCard title="Other Information">
            <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Salesperson</label>
                {headerEditing ? (
                  <select
                    value={headerForm.salesperson_id ?? ""}
                    onChange={(e) => setHeaderForm({ ...headerForm, salesperson_id: e.target.value || null })}
                    className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
                  >
                    <option value="">— unassigned —</option>
                    {/* The assigned user stays selectable even if they have since
                        been deactivated and dropped out of the directory. */}
                    {order.salesperson_id &&
                      !directoryUsers.some((u) => u.id === order.salesperson_id) && (
                        <option value={order.salesperson_id}>
                          {order.salesperson_name ?? "Current salesperson"}
                        </option>
                      )}
                    {directoryUsers.map((u) => (
                      <option key={u.id} value={u.id}>{u.full_name ?? u.email}</option>
                    ))}
                  </select>
                ) : (
                  <p className="text-sm text-foreground">
                    {order.salesperson_name ?? <span className="text-muted-foreground">Unassigned</span>}
                  </p>
                )}
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Customer Reference</label>
                <p className="text-sm text-foreground">{order.client_reference ?? <span className="text-muted-foreground">—</span>}</p>
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Payment Terms</label>
                <p className="text-sm text-foreground">
                  {order.payment_terms === null
                    ? <span className="text-muted-foreground">—</span>
                    : `${order.payment_terms} days`}
                </p>
              </div>
              <div className="flex flex-col gap-1 sm:col-span-2">
                <label className="text-xs font-medium text-muted-foreground">Additional Quote Info</label>
                <p className="text-sm text-foreground whitespace-pre-wrap">
                  {order.additional_info ?? <span className="text-muted-foreground">—</span>}
                </p>
              </div>
            </div>

            {!headerEditing && isEditable && (
              <p className="pb-4 text-xs text-muted-foreground">
                Use Edit in Order Details above to change these.
              </p>
            )}
          </SectionCard>
        )}

        {/* The quotation's history: status changes, Mark Lost / Restore notes,
            comments — the Chatter thread, opted in for quotations (decision N6). */}
        <Chatter resModel="sale_orders" resId={id} activities startFolded />
      </div>

      <SendQuotationPanel
        orderId={id}
        orderName={order.name}
        open={sendPanelOpen}
        onClose={() => setSendPanelOpen(false)}
      />

      <MarkLostDialog
        open={markLostOpen}
        message={
          <>
            Mark <span className="font-medium text-foreground">{order.name ?? "this quotation"}</span> as lost?
            It leaves the open pipeline; a Sales Manager can restore it later.
          </>
        }
        pending={markLostMutation.isPending}
        error={markLostMutation.error}
        onConfirm={(payload) => markLostMutation.mutate(payload)}
        onCancel={() => { setMarkLostOpen(false); markLostMutation.reset(); }}
      />

      <Modal
        open={descEditTarget !== null}
        onClose={() => { setDescEditTarget(null); setDescDraft(""); }}
        title="Line Description"
        maxWidth="max-w-4xl"
      >
        <RichTextEditor
          value={descDraft}
          onChange={setDescDraft}
          placeholder="Describe this line item — supports tables, lists and styling…"
          minHeightClass="min-h-[10rem]"
        />
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => { setDescEditTarget(null); setDescDraft(""); }}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={saveDescription}
            className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            Done
          </button>
        </div>
      </Modal>

      <Modal
        open={viewDescHtml !== null}
        onClose={() => setViewDescHtml(null)}
        title="Line Description"
        maxWidth="max-w-4xl"
      >
        <RichTextEditor value={viewDescHtml ?? ""} onChange={() => {}} readOnly maxHeightClass="max-h-[60vh]" />
        <div className="mt-4 flex justify-end">
          <button
            type="button"
            onClick={() => setViewDescHtml(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
          >
            Close
          </button>
        </div>
      </Modal>

      {/* Create Invoice Modal */}
      {invoiceModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
          <div className="w-full max-w-md rounded-xl border border-border bg-card shadow-lg">
            <div className="flex items-center justify-between px-5 py-4 border-b border-border">
              <h2 className="text-sm font-semibold text-foreground">Create Invoice</h2>
              <button
                onClick={() => setInvoiceModalOpen(false)}
                className="rounded-md p-1 text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors"
              >
                <X className="size-4" />
              </button>
            </div>
            <div className="px-5 py-4 flex flex-col gap-4">
              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-medium text-muted-foreground">Journal</label>
                <select
                  value={invoiceForm.journal_id}
                  onChange={(e) => setInvoiceForm({ ...invoiceForm, journal_id: e.target.value })}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                >
                  <option value="">— select journal —</option>
                  {(saleJournals.length > 0 ? saleJournals : journals).map((j) => (
                    <option key={j.id} value={j.id}>{j.code} – {j.name}</option>
                  ))}
                </select>
              </div>
              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-medium text-muted-foreground">Revenue Account</label>
                <select
                  value={invoiceForm.account_id}
                  onChange={(e) => setInvoiceForm({ ...invoiceForm, account_id: e.target.value })}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                >
                  <option value="">— select account —</option>
                  {(incomeAccounts.length > 0 ? incomeAccounts : accounts).map((a) => (
                    <option key={a.id} value={a.id}>{a.code} – {a.name}</option>
                  ))}
                </select>
              </div>
              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-medium text-muted-foreground">Invoice Date</label>
                <input
                  type="date"
                  value={invoiceForm.invoice_date}
                  onChange={(e) => setInvoiceForm({ ...invoiceForm, invoice_date: e.target.value })}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-medium text-muted-foreground">Due Date <span className="text-muted-foreground/60">(optional)</span></label>
                <input
                  type="date"
                  value={invoiceForm.due_date ?? ""}
                  onChange={(e) => setInvoiceForm({ ...invoiceForm, due_date: e.target.value || null })}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </div>

              {createInvoiceMutation.error && (
                <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                  <AlertCircle className="size-3.5 shrink-0" />
                  {createInvoiceMutation.error.message}
                </div>
              )}
            </div>
            <div className="flex justify-end gap-2 px-5 py-4 border-t border-border">
              <button
                onClick={() => setInvoiceModalOpen(false)}
                className="rounded-lg border border-border px-4 py-2 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
              >
                Cancel
              </button>
              <button
                disabled={!invoiceForm.journal_id || !invoiceForm.account_id || !invoiceForm.invoice_date || createInvoiceMutation.isPending}
                onClick={() => createInvoiceMutation.mutate()}
                className="flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              >
                {createInvoiceMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                {createInvoiceMutation.isPending ? "Creating…" : "Create Invoice"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
