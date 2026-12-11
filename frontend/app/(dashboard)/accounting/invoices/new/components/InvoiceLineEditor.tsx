"use client";

import { useState, useRef, useEffect, useLayoutEffect } from "react";
import { createPortal } from "react-dom";
import { Trash2, Plus, Pencil, ChevronDown, Package } from "lucide-react";
import type { AccountResponse, InvoiceLine, TaxResponse } from "@/lib/accounting";
import {
  formatCurrency,
  cleanDecimalInput,
  decimalsIn,
  MAX_AMOUNT,
  MAX_QUANTITY,
} from "@/lib/accounting";
import type { FieldErrors } from "@/lib/api-errors";
import { Modal } from "@/components/shared/Modal";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { ProductCombobox } from "@/components/shared/ProductCombobox";
import type { ProductSearchResult } from "@/lib/products";
import { isRichTextEmpty, plainTextToRichText, richTextToPlain } from "@/lib/rich-text";

export interface LineItem {
  _key: string;
  description: string;
  quantity: string;
  price_unit: string;
  discount: string;
  account_id: string;
  tax_ids: string[];
  /** NAP-141 — set when the line came from a stock transfer. */
  product_id?: string | null;
  /** Which transfers this line settles, and how much of each. */
  settlements?: { stock_move_id: string; quantity: string }[];
}

/** Pre-tax line amount (quantity × price × (1 − discount)). A discount is
 *  held to 0–100 % here, as the API holds it, so a preview can never go
 *  negative (CB-06). */
export function computeLineTotal(line: LineItem): number {
  const qty = parseFloat(line.quantity);
  const price = parseFloat(line.price_unit);
  const disc = Math.min(Math.max(parseFloat(line.discount) || 0, 0), 100);
  if (!isFinite(qty) || !isFinite(price) || qty <= 0 || price < 0) return 0;
  return qty * price * (1 - disc / 100);
}

/** Round to cents — totals are summed from the amounts the user sees (CB-09). */
export function roundMoney(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

/**
 * Mirror of the backend `_compute_line_taxes` (Odoo-14 compatible) so the editor
 * can preview tax and tax-inclusive totals before saving. Returns the pre-tax
 * subtotal (raw), the tax amount, and the line total (price_total).
 */
export function computeLineAmounts(
  line: LineItem,
  taxes: TaxResponse[],
): { subtotal: number; tax: number; total: number } {
  const raw = computeLineTotal(line);
  const qty = parseFloat(line.quantity) || 0;
  const selected = taxes
    .filter((t) => line.tax_ids.includes(t.id))
    .sort((a, b) => a.sequence - b.sequence);
  if (selected.length === 0 || raw <= 0) {
    return { subtotal: raw, tax: 0, total: raw };
  }

  // Phase 1 — back out price-inclusive taxes to find the net base.
  let base = raw;
  for (const t of selected) {
    if (!t.price_include) continue;
    const amt = parseFloat(t.amount) || 0;
    if (t.amount_type === "percent") base = base / (1 + amt / 100);
    else if (t.amount_type === "division") base = base * (1 - amt / 100);
    else if (t.amount_type === "fixed") base = base - amt * qty;
  }

  // Phase 2 — compute each tax sequentially.
  let running = base;
  let totalTax = 0;
  for (const t of selected) {
    const amt = parseFloat(t.amount) || 0;
    let tx = 0;
    if (t.amount_type === "percent") tx = (running * amt) / 100;
    else if (t.amount_type === "fixed") tx = amt * qty;
    else if (t.amount_type === "division") {
      const r = amt / 100;
      tx = r < 1 ? (running * r) / (1 - r) : 0;
    }
    totalTax += tx;
    if (t.include_base_amount) running += tx;
  }

  return { subtotal: raw, tax: totalTax, total: base + totalTax };
}

// ── Validation (mirrors InvoiceLineCreate in backend accounting/schemas.py) ──

export interface LineErrors {
  description?: string;
  quantity?: string;
  price_unit?: string;
  discount?: string;
  account_id?: string;
  /** Anything the API said about the line that no input owns (taxes, stock links). */
  row?: string;
}
export type LineField = keyof LineErrors;
export type LineErrorMap = Record<string, LineErrors>;

/** Raw (HTML) length the API accepts for a line description. */
export const MAX_DESCRIPTION_LENGTH = 50_000;

function checkLine(line: LineItem): LineErrors {
  const le: LineErrors = {};
  if (isRichTextEmpty(line.description)) le.description = "Description is required.";
  else if (line.description.length > MAX_DESCRIPTION_LENGTH)
    le.description = "Description must be 50000 characters or fewer.";

  const qtyStr = line.quantity.trim();
  const qty = parseFloat(qtyStr);
  if (qtyStr === "" || !isFinite(qty)) le.quantity = "Quantity is required.";
  else if (qty <= 0) le.quantity = "Quantity must be greater than 0.";
  else if (qty > MAX_QUANTITY) le.quantity = "Quantity must be 9,999,999,999.9999 or less.";
  else if (decimalsIn(qtyStr) > 6) le.quantity = "Quantity can have at most 6 decimal places.";

  const priceStr = line.price_unit.trim();
  const price = parseFloat(priceStr);
  if (priceStr === "" || !isFinite(price)) le.price_unit = "Unit price is required.";
  else if (price < 0) le.price_unit = "Unit price can't be negative.";
  else if (price > MAX_AMOUNT) le.price_unit = "Unit price must be 9,999,999,999.99 or less.";
  else if (decimalsIn(priceStr) > 6) le.price_unit = "Unit price can have at most 6 decimal places.";

  const discStr = line.discount.trim();
  if (discStr !== "") {
    const disc = parseFloat(discStr);
    if (!isFinite(disc)) le.discount = "Discount must be a number.";
    else if (disc < 0 || disc > 100) le.discount = "Discount must be between 0 and 100.";
    else if (decimalsIn(discStr) > 2) le.discount = "Discount can have at most 2 decimal places.";
  }

  if (!line.account_id) le.account_id = "Account is required.";
  return le;
}

/** Every problem on every line at once (CB-18), keyed by the line's `_key`. */
export function validateLineItems(lines: LineItem[]): LineErrorMap {
  const out: LineErrorMap = {};
  for (const line of lines) {
    const le = checkLine(line);
    if (Object.keys(le).length > 0) out[line._key] = le;
  }
  return out;
}

const LINE_INPUT_FIELDS = new Set<LineField>([
  "description",
  "quantity",
  "price_unit",
  "discount",
  "account_id",
]);

/**
 * Put the API's per-line messages (`lines.0.price_unit`, …) under the line
 * they belong to. `lines` must be the array that was sent, in order.
 */
export function lineErrorsFromApi(fields: FieldErrors, lines: { _key: string }[]): LineErrorMap {
  const out: LineErrorMap = {};
  for (const [key, message] of Object.entries(fields)) {
    const m = /^lines\.(\d+)(?:\.([a-z_]+))?/.exec(key);
    if (!m) continue;
    const line = lines[Number(m[1])];
    if (!line) continue;
    const field = (m[2] ?? "row") as LineField;
    const slot: LineField = LINE_INPUT_FIELDS.has(field) && key.split(".").length === 3 ? field : "row";
    const le = (out[line._key] ??= {});
    le[slot] = le[slot] ? `${le[slot]} ${message}` : message;
  }
  return out;
}

/** The API's messages that are not about one line — `lines` itself included. */
export function headerErrorsFromApi(fields: FieldErrors): FieldErrors {
  const out: FieldErrors = {};
  for (const [key, message] of Object.entries(fields)) {
    if (/^lines\.\d+/.test(key)) continue;
    out[key] = message;
  }
  return out;
}

/** Remove one line field's error — call when that field changes (CB-20). */
export function clearLineError(errors: LineErrorMap, key: string, field: LineField): LineErrorMap {
  const le = errors[key];
  if (!le || !(field in le)) return errors;
  const nextLine = { ...le };
  delete nextLine[field];
  delete nextLine.row;
  const next = { ...errors };
  if (Object.keys(nextLine).length === 0) delete next[key];
  else next[key] = nextLine;
  return next;
}

/** A stored line as an editable row — 6-dp decimals trimmed ("2.000000" → "2"), never rounded. */
export function lineItemFromInvoiceLine(l: InvoiceLine, key: string = l.id): LineItem {
  return {
    _key: key,
    description: l.description,
    quantity: cleanDecimalInput(l.quantity, 6),
    price_unit: cleanDecimalInput(l.price_unit, 6),
    discount: parseFloat(l.discount ?? "0") ? cleanDecimalInput(l.discount, 2) : "",
    account_id: l.account_id,
    tax_ids: l.tax_ids ?? [],
  };
}

/** True once the user has typed anything into the line table. */
export function linesTouched(lines: LineItem[]): boolean {
  if (lines.length !== 1) return true;
  const l = lines[0];
  return (
    !isRichTextEmpty(l.description) ||
    l.quantity !== "1" ||
    l.price_unit !== "" ||
    l.discount !== "" ||
    l.account_id !== "" ||
    l.tax_ids.length > 0 ||
    !!l.settlements?.length
  );
}

/** Line-level error text, small, under its input. */
function LineErrorText({ children }: { children?: string }) {
  if (!children) return null;
  return <p className="mt-0.5 text-[10px] leading-tight text-destructive">{children}</p>;
}

interface Props {
  lines: LineItem[];
  accounts: AccountResponse[];
  /**
   * When set, the line-account dropdown only offers accounts of these types
   * (e.g. ["income"] for customer invoices, ["expense", "asset"] for bills).
   * A line's already-selected account is always kept selectable so existing
   * documents still display correctly. Defaults to offering every account.
   */
  accountTypes?: string[];
  /**
   * Which of the product's description fields to prefer when a line's
   * optional product picker is used — "sale" for customer invoices,
   * "purchase" for vendor bills. Omit to use the product's generic
   * description. Picking a product is always optional; typing a free-text
   * description with no product selected works exactly as before.
   */
  productDescriptionField?: "sale" | "purchase";
  /** Taxes selectable on lines (already scoped to sale/purchase by the caller). */
  taxes?: TaxResponse[];
  currency: string;
  errors?: LineErrorMap;
  onChange: (lines: LineItem[]) => void;
  /** Called with each field a change touched, so the parent can clear that
   *  field's error (CB-20). */
  onFieldChange?: (key: string, field: LineField) => void;
  disabled?: boolean;
}

function emptyLine(): LineItem {
  return {
    _key: crypto.randomUUID(),
    description: "",
    quantity: "1",
    price_unit: "",
    discount: "",
    account_id: "",
    tax_ids: [],
  };
}

// ── Per-line tax multi-select ────────────────────────────────────────────────

function TaxSelect({
  selected,
  taxes,
  disabled,
  onChange,
}: {
  selected: string[];
  taxes: TaxResponse[];
  disabled?: boolean;
  onChange: (ids: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number; width: number } | null>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  // Position a fixed dropdown relative to the trigger. Rendered in a portal so
  // it escapes the table's `overflow-x-auto` clipping context.
  useLayoutEffect(() => {
    if (!open || !btnRef.current) return;
    function place() {
      const r = btnRef.current!.getBoundingClientRect();
      const width = 224; // w-56
      const left = Math.min(r.left, window.innerWidth - width - 8);
      setPos({ top: r.bottom + 4, left: Math.max(8, left), width });
    }
    place();
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function onDocClick(e: MouseEvent) {
      const target = e.target as Node;
      if (btnRef.current?.contains(target) || panelRef.current?.contains(target)) return;
      setOpen(false);
    }
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [open]);

  const selectedTaxes = taxes.filter((t) => selected.includes(t.id));
  const label =
    selectedTaxes.length === 0
      ? "—"
      : selectedTaxes.length === 1
        ? selectedTaxes[0].name
        : `${selectedTaxes.length} taxes`;

  function toggle(id: string) {
    onChange(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);
  }

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        disabled={disabled || taxes.length === 0}
        onClick={() => setOpen((v) => !v)}
        title={taxes.length === 0 ? "No taxes configured" : "Select taxes"}
        className="flex h-8 w-full items-center justify-between gap-1 rounded border border-input bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-ring disabled:opacity-50"
      >
        <span className={`min-w-0 flex-1 truncate text-left ${selectedTaxes.length ? "text-foreground" : "text-muted-foreground"}`}>
          {label}
        </span>
        <ChevronDown className="size-3 shrink-0 text-muted-foreground" />
      </button>
      {open && pos && createPortal(
        <div
          ref={panelRef}
          style={{ position: "fixed", top: pos.top, left: pos.left, width: pos.width }}
          className="z-50 max-h-48 overflow-auto rounded-md border border-border bg-card p-1 shadow-lg"
        >
          {taxes.map((t) => (
            <label
              key={t.id}
              className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-xs hover:bg-muted/50"
            >
              <input
                type="checkbox"
                className="size-3.5 rounded border-input accent-primary"
                checked={selected.includes(t.id)}
                onChange={() => toggle(t.id)}
              />
              <span className="min-w-0 flex-1 truncate text-foreground">{t.name}</span>
              <span className="shrink-0 text-muted-foreground">
                {t.amount_type === "fixed" ? parseFloat(t.amount) : `${parseFloat(t.amount)}%`}
              </span>
            </label>
          ))}
        </div>,
        document.body,
      )}
    </>
  );
}

// ── Per-line product picker (optional — fills the description, doesn't
// replace it; the free-text description stays the field of record) ────────

function ProductPicker({
  disabled,
  onSelect,
}: {
  disabled?: boolean;
  onSelect: (result: ProductSearchResult) => void;
}) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number; width: number } | null>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!open || !btnRef.current) return;
    function place() {
      const r = btnRef.current!.getBoundingClientRect();
      const width = 288; // w-72
      const left = Math.min(r.left, window.innerWidth - width - 8);
      setPos({ top: r.bottom + 4, left: Math.max(8, left), width });
    }
    place();
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function onDocClick(e: MouseEvent) {
      const target = e.target as Node;
      if (btnRef.current?.contains(target) || panelRef.current?.contains(target)) return;
      setOpen(false);
    }
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [open]);

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        title="Fill from a product (optional)"
        className="flex h-8 shrink-0 items-center justify-center rounded border border-input bg-background px-1.5 text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors disabled:opacity-50"
      >
        <Package className="size-3.5" />
      </button>
      {open && pos && createPortal(
        <div
          ref={panelRef}
          style={{ position: "fixed", top: pos.top, left: pos.left, width: pos.width }}
          className="z-50 rounded-md border border-border bg-card p-1.5 shadow-lg"
        >
          <ProductCombobox
            autoFocus
            placeholder="Search products…"
            onSelect={(result) => {
              onSelect(result);
              setOpen(false);
            }}
          />
        </div>,
        document.body,
      )}
    </>
  );
}

/** Prefer the description written for this document's side (sale/purchase);
 *  fall back to the product's generic description, then its name, so picking
 *  a product always fills the field with something rather than leaving it
 *  blank when the preferred field was never filled in on the product. */
function productDescription(
  result: ProductSearchResult,
  field?: "sale" | "purchase",
): string {
  const preferred =
    field === "sale" ? result.description_sale : field === "purchase" ? result.description_purchase : null;
  // A product description may be plain text (written before it became rich
  // text, or imported): one paragraph per line keeps its line breaks here.
  return plainTextToRichText(preferred || result.description) || result.display_name;
}

export function InvoiceLineEditor({
  lines,
  accounts,
  accountTypes,
  productDescriptionField,
  taxes = [],
  currency,
  errors = {},
  onChange,
  onFieldChange,
  disabled,
}: Props) {
  const offeredAccounts = accountTypes
    ? accounts.filter((a) => accountTypes.includes(a.type))
    : accounts;

  /** Accounts to show in one line's dropdown — the filtered set, plus the
   *  line's current account if it falls outside the filter (so edits render). */
  function accountOptions(currentId: string) {
    if (!accountTypes || !currentId) return offeredAccounts;
    if (offeredAccounts.some((a) => a.id === currentId)) return offeredAccounts;
    const current = accounts.find((a) => a.id === currentId);
    return current ? [...offeredAccounts, current] : offeredAccounts;
  }
  // Rich-text description editor (opened per line in a modal — a full
  // WYSIWYG with tables doesn't fit an inline table cell).
  const [editIdx, setEditIdx] = useState<number | null>(null);
  const [draft, setDraft] = useState("");

  function updateLine(index: number, patch: Partial<LineItem>) {
    const next = lines.map((l, i) => (i === index ? { ...l, ...patch } : l));
    onChange(next);
    const key = lines[index]?._key;
    if (key && onFieldChange) {
      for (const field of Object.keys(patch)) {
        if (LINE_INPUT_FIELDS.has(field as LineField)) onFieldChange(key, field as LineField);
      }
    }
  }

  function openDescriptionEditor(index: number) {
    setDraft(lines[index]?.description ?? "");
    setEditIdx(index);
  }

  function saveDescription() {
    if (editIdx !== null) updateLine(editIdx, { description: draft });
    setEditIdx(null);
    setDraft("");
  }

  function addLine() {
    onChange([...lines, emptyLine()]);
  }

  function removeLine(index: number) {
    if (lines.length === 1) return;
    onChange(lines.filter((_, i) => i !== index));
  }

  const inputClass = (hasError?: string) =>
    `h-8 w-full rounded border bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-ring disabled:opacity-50 ${
      hasError ? "border-destructive" : "border-input"
    }`;

  const selectClass = (hasError?: string) =>
    `h-8 w-full rounded border bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-ring disabled:opacity-50 ${
      hasError ? "border-destructive" : "border-input"
    }`;

  return (
    <div className="w-full">
      <div className="overflow-x-auto">
        <table className="w-full table-fixed text-xs">
          <thead>
            <tr className="border-b border-border text-left text-muted-foreground">
              <th className="pb-2 pr-2 font-medium w-[26%]">Description</th>
              <th className="pb-2 pr-2 font-medium w-[7%]">Qty</th>
              <th className="pb-2 pr-2 font-medium w-[10%]">Unit Price</th>
              <th className="pb-2 pr-2 font-medium w-[7%]">Disc %</th>
              <th className="pb-2 pr-2 font-medium w-[13%]">Tax</th>
              <th className="pb-2 pr-2 font-medium w-[21%]">Account</th>
              <th className="pb-2 pr-2 font-medium w-[10%] text-right">Total</th>
              <th className="pb-2 w-[6%]" />
            </tr>
          </thead>
          <tbody>
            {lines.map((line, i) => {
              const lineErr = errors[line._key] ?? {};
              const { total } = computeLineAmounts(line, taxes);
              return (
                <tr key={line._key} className="border-b border-border/50 last:border-0">
                  <td className="py-1.5 pr-2 align-top">
                    <div>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => openDescriptionEditor(i)}
                          disabled={disabled}
                          title={richTextToPlain(line.description) || "Edit description"}
                          aria-label="Edit description"
                          className={`flex h-8 w-full items-center gap-1.5 rounded border bg-background px-2 text-left text-xs focus:outline-none focus:ring-1 focus:ring-ring disabled:opacity-50 ${
                            lineErr.description ? "border-destructive" : "border-input"
                          }`}
                        >
                          <span
                            className={`min-w-0 flex-1 truncate ${
                              richTextToPlain(line.description)
                                ? "text-foreground"
                                : "text-muted-foreground"
                            }`}
                          >
                            {richTextToPlain(line.description).slice(0, 140) || "Item description — click to edit"}
                          </span>
                          <Pencil className="size-3 shrink-0 text-muted-foreground" />
                        </button>
                        <ProductPicker
                          disabled={disabled}
                          onSelect={(result) =>
                            updateLine(i, {
                              product_id: result.variant_id,
                              description: productDescription(result, productDescriptionField),
                            })
                          }
                        />
                      </div>
                      <LineErrorText>{lineErr.description}</LineErrorText>
                      <LineErrorText>{lineErr.row}</LineErrorText>
                    </div>
                  </td>
                  <td className="py-1.5 pr-2 align-top">
                    <div>
                      <input
                        type="number"
                        inputMode="decimal"
                        value={line.quantity}
                        onChange={(e) => updateLine(i, { quantity: e.target.value })}
                        min="0"
                        max={MAX_QUANTITY}
                        step="any"
                        aria-label="Quantity"
                        aria-invalid={!!lineErr.quantity}
                        disabled={disabled}
                        className={inputClass(lineErr.quantity)}
                      />
                      <LineErrorText>{lineErr.quantity}</LineErrorText>
                    </div>
                  </td>
                  <td className="py-1.5 pr-2 align-top">
                    <div>
                      <input
                        type="number"
                        inputMode="decimal"
                        value={line.price_unit}
                        onChange={(e) => updateLine(i, { price_unit: e.target.value })}
                        min="0"
                        max={MAX_AMOUNT}
                        step="any"
                        placeholder="0.00"
                        aria-label="Unit price"
                        aria-invalid={!!lineErr.price_unit}
                        disabled={disabled}
                        className={inputClass(lineErr.price_unit)}
                      />
                      <LineErrorText>{lineErr.price_unit}</LineErrorText>
                    </div>
                  </td>
                  <td className="py-1.5 pr-2 align-top">
                    <div>
                      <input
                        type="number"
                        inputMode="decimal"
                        value={line.discount}
                        onChange={(e) => updateLine(i, { discount: e.target.value })}
                        min="0"
                        max="100"
                        step="0.01"
                        placeholder="0"
                        aria-label="Discount %"
                        aria-invalid={!!lineErr.discount}
                        disabled={disabled}
                        className={inputClass(lineErr.discount)}
                      />
                      <LineErrorText>{lineErr.discount}</LineErrorText>
                    </div>
                  </td>
                  <td className="py-1.5 pr-2 align-top">
                    <TaxSelect
                      selected={line.tax_ids}
                      taxes={taxes}
                      disabled={disabled}
                      onChange={(ids) => updateLine(i, { tax_ids: ids })}
                    />
                  </td>
                  <td className="py-1.5 pr-2 align-top">
                    <div>
                      <select
                        value={line.account_id}
                        onChange={(e) => updateLine(i, { account_id: e.target.value })}
                        disabled={disabled}
                        aria-label="Account"
                        aria-invalid={!!lineErr.account_id}
                        title={(() => {
                          const a = accounts.find((x) => x.id === line.account_id);
                          return a ? `${a.code} — ${a.name}` : undefined;
                        })()}
                        className={selectClass(lineErr.account_id)}
                      >
                        <option value="">Select account…</option>
                        {accountOptions(line.account_id).map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.code} — {a.name}
                          </option>
                        ))}
                      </select>
                      <LineErrorText>{lineErr.account_id}</LineErrorText>
                    </div>
                  </td>
                  <td className="py-1.5 pr-2 pt-3 text-right font-medium tabular-nums align-top">
                    {formatCurrency(total, currency)}
                  </td>
                  <td className="py-1.5 align-top">
                    <button
                      type="button"
                      onClick={() => removeLine(i)}
                      disabled={disabled || lines.length === 1}
                      className="flex items-center justify-center size-7 rounded text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors disabled:opacity-30 disabled:pointer-events-none"
                      title={lines.length === 1 ? "A document needs at least one line" : "Remove line"}
                      aria-label="Remove line"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <button
        type="button"
        onClick={addLine}
        disabled={disabled}
        className="mt-3 flex items-center gap-1.5 text-xs text-primary hover:text-primary/80 transition-colors disabled:opacity-50"
      >
        <Plus className="size-3.5" />
        Add line
      </button>

      <Modal
        open={editIdx !== null}
        onClose={() => { setEditIdx(null); setDraft(""); }}
        title="Line description"
        maxWidth="max-w-2xl"
      >
        <RichTextEditor
          value={draft}
          onChange={setDraft}
          placeholder="Describe this line item — supports tables, lists and styling…"
          minHeightClass="min-h-[10rem]"
        />
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => { setEditIdx(null); setDraft(""); }}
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
    </div>
  );
}

export { emptyLine };
