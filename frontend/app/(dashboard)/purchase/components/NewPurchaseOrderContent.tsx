"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, Loader2, AlertCircle } from "lucide-react";

import { createPurchaseOrder, PurchaseOrderCreatePayload } from "@/lib/purchasing";
import { getPartners } from "@/lib/partners";
import { searchProducts, selectSeller, type ProductSearchResult } from "@/lib/products";
import { fetchTaxes } from "@/lib/accounting";
import { computeLineAmounts } from "@/lib/tax-math";
import { queryKeys } from "@/lib/query-keys";
import { TaxSelect } from "@/components/shared/TaxSelect";
import { cn } from "@/lib/utils";

const inputCls =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

interface LineItem {
  id: string;
  product_id: string | null;
  description: string;
  product_qty: number;
  price_unit: number;
  tax_ids: string[];
}

type TabType = "product" | "other";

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
    // shrink-0: these are flex items in a `flex flex-col` scroll container, so
    // without it a tall form compresses them, and the Line Items card
    // (overflow-hidden, for its rounded corners) clips its own totals footer.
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

export function NewPurchaseOrderContent() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [selectedTab, setSelectedTab] = useState<TabType>("product");
  const [vendorId, setVendorId] = useState("");
  const [dateOrder, setDateOrder] = useState(new Date().toISOString().split("T")[0]);
  const [datePlanned, setDatePlanned] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [note, setNote] = useState("");
  const [lines, setLines] = useState<LineItem[]>([
    { id: "1", product_id: null, description: "", product_qty: 1, price_unit: 0, tax_ids: [] },
  ]);
  const [formError, setFormError] = useState<string | null>(null);

  // The order can't be raised after the delivery it's planning for. Mirrors
  // the API rule (`_guard_order_dates`) so the form rejects it before submit.
  const datesOutOfOrder = Boolean(datePlanned && dateOrder && datePlanned < dateOrder);

  const { data: vendorsData, isLoading: vendorsLoading, error: vendorsError } = useQuery({
    queryKey: ["vendors"],
    queryFn: () => getPartners({ is_vendor: true, size: 100 }),
  });

  const { data: productsData, error: productsError } = useQuery({
    queryKey: ["products"],
    queryFn: () => searchProducts("", { limit: 100 }),
  });

  const { data: taxesData } = useQuery({
    queryKey: queryKeys.accounting.taxes(),
    queryFn: () => fetchTaxes(),
  });

  // Sale-only taxes are rejected by the backend, so don't offer them.
  const purchaseTaxes = (taxesData ?? []).filter(
    (t) => t.type_tax_use === "purchase" || t.type_tax_use === "none"
  );

  const vendors = vendorsData?.items ?? [];
  const products = (productsData ?? []).filter((p: ProductSearchResult) => p.variant_id).map((p: ProductSearchResult) => ({
    id: p.variant_id!,
    name: p.display_name,
    product_tmpl_id: p.product_tmpl_id,
  }));

  const createMutation = useMutation({
    mutationFn: async () => {
      if (!vendorId.trim()) {
        throw new Error("Vendor is required");
      }
      if (lines.length === 0) {
        throw new Error("At least one line item is required");
      }
      if (lines.some((l) => !l.description.trim())) {
        throw new Error("All line items must have a description");
      }
      if (lines.some((l) => !l.product_id)) {
        throw new Error("Every line item must have a product");
      }

      const payload: PurchaseOrderCreatePayload = {
        vendor_id: vendorId,
        date_order: dateOrder,
        currency,
        note: note || undefined,
        date_planned: datePlanned || undefined,
        lines: lines.map((line) => ({
          product_id: line.product_id ?? undefined,
          description: line.description,
          product_qty: line.product_qty,
          price_unit: line.price_unit,
          tax_ids: line.tax_ids,
        })),
      };

      return createPurchaseOrder(payload);
    },
    onSuccess: (order) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.purchase.all() });
      router.push(`/purchase/${order.id}`);
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    if (!vendorId.trim()) {
      setFormError("Vendor is required");
      return;
    }
    if (lines.length === 0) {
      setFormError("At least one line item is required");
      return;
    }
    if (lines.some((l) => !l.description.trim())) {
      setFormError("All line items must have a description");
      return;
    }
    if (lines.some((l) => !l.product_id)) {
      setFormError("Every line item must have a product");
      return;
    }
    // Matches the server: quantity > 0, unit price >= 0.
    if (lines.some((l) => !(l.product_qty > 0))) {
      setFormError("Quantity must be greater than zero on every line");
      return;
    }
    if (lines.some((l) => !(l.price_unit > 0))) {
      setFormError("Unit price must be greater than zero on every line");
      return;
    }
    if (datesOutOfOrder) {
      setFormError("Planned delivery cannot be earlier than the order date");
      return;
    }
    createMutation.mutate();
  };

  const addLine = () => {
    setLines([
      ...lines,
      {
        id: String(Date.now()),
        product_id: null,
        description: "",
        product_qty: 1,
        price_unit: 0,
        tax_ids: [],
      },
    ]);
  };

  const removeLine = (id: string) => {
    setLines(lines.filter((line) => line.id !== id));
  };

  const updateLine = (
    id: string,
    field: keyof LineItem,
    value: string | number | string[] | null
  ) => {
    setLines(
      lines.map((line) =>
        line.id === id
          ? { ...line, [field]: value }
          : line
      )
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
    setLines((prev) =>
      prev.map((line) =>
        line.id === id
          ? { ...line, product_id: productId, description: product?.name ?? line.description }
          : line
      )
    );

    if (!productId || !product?.product_tmpl_id || !vendorId) return;
    selectSeller(product.product_tmpl_id, { partner_id: vendorId, variant_id: productId })
      .then((seller) => {
        const price = seller ? Number(seller.price) : 0;
        if (!(price > 0)) return;
        setLines((prev) =>
          prev.map((line) => (line.id === id ? { ...line, price_unit: price } : line))
        );
      })
      .catch(() => {
        // No vendor price on file — leave the unit price for the user to fill in.
      });
  };

  /** Live preview of a line's amounts; the server recomputes authoritatively on save. */
  const lineAmounts = (line: LineItem) =>
    computeLineAmounts(
      purchaseTaxes.filter((t) => line.tax_ids.includes(t.id)),
      line.product_qty,
      line.price_unit
    );

  const totals = lines.reduce(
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

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Purchasing / New</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Purchase Order</h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => router.back()}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={createMutation.isPending || datesOutOfOrder || lines.some((l) => !l.product_id)}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {createMutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
            Save
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-border bg-card/30 shrink-0">
        <div className="flex gap-0 px-4">
          <button
            type="button"
            onClick={() => setSelectedTab("product")}
            className={cn(
              "px-4 py-3 text-sm font-medium border-b-2 transition-colors",
              selectedTab === "product"
                ? "border-primary text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            )}
          >
            Product
          </button>
          <button
            type="button"
            onClick={() => setSelectedTab("other")}
            className={cn(
              "px-4 py-3 text-sm font-medium border-b-2 transition-colors",
              selectedTab === "other"
                ? "border-primary text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            )}
          >
            Other Information
          </button>
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {(formError ?? createMutation.error) && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError ?? (createMutation.error instanceof Error ? createMutation.error.message : "Failed to create")}
          </div>
        )}

        {/* Product Tab */}
        {selectedTab === "product" && (
          <>
            {/* Basic Info */}
            <SectionCard title="Order Details">
              <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
                <Field label="Vendor" required>
                  <select
                    value={vendorId}
                    onChange={(e) => setVendorId(e.target.value)}
                    disabled={vendorsLoading}
                    className={cn(inputCls, "cursor-pointer disabled:opacity-50")}
                  >
                    <option value="">
                      {vendorsLoading ? "Loading vendors..." : vendors.length === 0 ? "No vendors found" : "Select a vendor"}
                    </option>
                    {vendors.map((vendor) => (
                      <option key={vendor.id} value={vendor.id}>
                        {vendor.name}
                      </option>
                    ))}
                  </select>
                  {vendorsError && (
                    <p className="text-xs text-destructive mt-1">Error loading vendors: {vendorsError instanceof Error ? vendorsError.message : "Unknown error"}</p>
                  )}
                </Field>

                <Field label="Order Date">
                  <input
                    type="date"
                    value={dateOrder}
                    onChange={(e) => setDateOrder(e.target.value)}
                    className={inputCls}
                  />
                </Field>

                <Field label="Planned Delivery">
                  <input
                    type="date"
                    value={datePlanned}
                    min={dateOrder || undefined}
                    onChange={(e) => setDatePlanned(e.target.value)}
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
                    value={currency}
                    onChange={(e) => setCurrency(e.target.value)}
                    className={cn(inputCls, "cursor-pointer")}
                  >
                    <option>USD</option>
                    <option>EUR</option>
                    <option>GBP</option>
                    <option>JPY</option>
                    <option>AUD</option>
                    <option>CAD</option>
                    <option>CHF</option>
                    <option>CNY</option>
                    <option>INR</option>
                    <option>KES</option>
                  </select>
                </Field>
              </div>
            </SectionCard>

            {/* Line Items */}
            <SectionCard title="Line Items" className="overflow-hidden">
              {productsError && (
                <div className="px-4 py-3 bg-destructive/5 border border-destructive/30 rounded-lg text-xs text-destructive mb-4">
                  Error loading products: {productsError instanceof Error ? productsError.message : "Unknown error"}
                </div>
              )}
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border bg-muted/30">
                      <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                        Product <span className="text-destructive">*</span>
                      </th>
                      <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Description</th>
                      <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Qty</th>
                      <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Unit Price</th>
                      <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Taxes</th>
                      <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Subtotal</th>
                      <th className="w-10 py-2.5" />
                    </tr>
                  </thead>
                  <tbody>
                    {lines.map((line) => (
                      <tr key={line.id} className="border-b border-border last:border-0 hover:bg-muted/20">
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
                              updateLine(line.id, "product_qty", parseFloat(e.target.value) || 0)
                            }
                            placeholder="0"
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
                              updateLine(line.id, "price_unit", parseFloat(e.target.value) || 0)
                            }
                            placeholder="0"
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
                            onChange={(ids: string[]) => updateLine(line.id, "tax_ids", ids)}
                          />
                        </td>
                        <td className="px-4 py-3 text-right font-mono font-medium text-sm">
                          {lineAmounts(line).subtotal.toFixed(2)}
                        </td>
                        <td className="px-4 py-3">
                          <button
                            type="button"
                            onClick={() => removeLine(line.id)}
                            disabled={lines.length === 1}
                            className={cn(
                              "flex items-center justify-center size-6 rounded-lg hover:bg-destructive/10 transition-colors",
                              lines.length === 1 && "opacity-40 cursor-not-allowed"
                            )}
                          >
                            <Trash2 className="size-3.5 text-destructive" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Add Line Button */}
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

              {/* Totals */}
              <div className="px-4 py-4 bg-muted/20 border-t border-border">
                <div className="ml-auto max-w-xs space-y-2">
                  <div className="flex justify-between text-sm">
                    <span className="text-muted-foreground">Subtotal:</span>
                    <span className="font-mono">{totals.subtotal.toFixed(2)}</span>
                  </div>
                  <div className="flex justify-between text-sm">
                    <span className="text-muted-foreground">Tax:</span>
                    <span className="font-mono">{totals.tax.toFixed(2)}</span>
                  </div>
                  <div className="flex justify-between text-base font-semibold border-t border-border pt-2 mt-2">
                    <span>Total:</span>
                    <span className="font-mono">{totals.total.toFixed(2)}</span>
                  </div>
                </div>
              </div>
            </SectionCard>
          </>
        )}

        {/* Other Information Tab */}
        {selectedTab === "other" && (
          <>
            <SectionCard title="Other Information">
              <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
                <Field label="Purchase Representative">
                  <div className="rounded-lg border border-border bg-muted px-3 py-2 text-sm text-muted-foreground">
                    Logged-in user (readonly)
                  </div>
                </Field>

                <div />

                <div className="sm:col-span-2">
                  <Field label="Notes">
                    <textarea
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      placeholder="Add any additional notes..."
                      rows={4}
                      className={cn(inputCls, "w-full resize-none")}
                    />
                  </Field>
                </div>
              </div>
            </SectionCard>
          </>
        )}
      </div>
    </form>
  );
}
