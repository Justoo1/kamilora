"use client";

import Link from "next/link";

import { useState, useEffect, useMemo } from "react";
import { Search, Plus, Pencil, Trash2, AlertCircle, Loader2, FolderTree } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Breadcrumbs, PrimaryButton } from "@/components/erp";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  fetchProductCategories,
  createProductCategory,
  updateProductCategory,
  deleteProductCategory,
  type CostMethod,
  type ProductCategory,
} from "@/lib/products";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

const inputClass =
  "w-full rounded-lg border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary";

function CategoryModal({
  open, onClose, initial, allRows, onSaved,
}: {
  open: boolean;
  onClose: () => void;
  initial?: ProductCategory | null;
  allRows: ProductCategory[];
  onSaved: (c: ProductCategory) => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [parentId, setParentId] = useState(initial?.parent_id ?? "");
  const [costMethod, setCostMethod] = useState<CostMethod>(
    initial?.cost_method ?? "standard",
  );
  // Odoo's `property_valuation`: manual_periodic / real_time.
  const [valuation, setValuation] = useState<"manual" | "automated">(
    initial?.stock_valuation ? "automated" : "manual",
  );
  /** Blank means "inherit", which is a real answer and not a missing one — so
   *  it is held as a string rather than a number, and only turned into one on
   *  save. A number state would have to pick some sentinel for "empty", and
   *  every sentinel here is also a legal horizon. */
  const [horizon, setHorizon] = useState(
    initial?.expiry_horizon_days?.toString() ?? "",
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setParentId(initial?.parent_id ?? "");
      setCostMethod(initial?.cost_method ?? "standard");
      setValuation(initial?.stock_valuation ? "automated" : "manual");
      setHorizon(initial?.expiry_horizon_days?.toString() ?? "");
      setError(null);
    }
  }, [open, initial]);

  const parentOptions = useMemo(
    () => allRows.filter((r) => r.id !== initial?.id),
    [allRows, initial],
  );

  /* A new category holds nothing, so there is nothing in it that could expire
     and nothing for a window to act on. It earns the field once it has a
     product tracked by batch or serial under it. */
  const showHorizon = Boolean(initial?.has_tracked_products);

  async function handleSubmit() {
    if (!name.trim()) { setError("Name is required."); return; }
    if (horizon.trim() !== "") {
      const days = Number(horizon);
      if (!Number.isInteger(days) || days < 0 || days > 3650) {
        setError("Expiry warning must be a whole number of days, 0 to 3650.");
        return;
      }
    }
    setSubmitting(true);
    setError(null);
    const payload = {
      name: name.trim(),
      // Explicit null is "a root of its own"; the server treats that as a
      // different request from omitting the field.
      parent_id: parentId || null,
      cost_method: costMethod,
      // Explicit null, not omitted: clearing the box has to mean "go back to
      // inheriting", and omitting the field would mean "leave it as it was".
      expiry_horizon_days: horizon.trim() === "" ? null : Number(horizon),
      stock_valuation: valuation === "automated",
      // The five stock accounts are not sent. `_apply_category_valuation` on
      // the server fills every blank from the seeded chart when valuation is
      // turned on — which is what this form did anyway, after showing five
      // dropdowns to somebody who came here to name a category.
    };
    try {
      const saved = initial
        ? await updateProductCategory(initial.id, payload)
        : await createProductCategory(payload);
      onSaved(saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save category.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={initial ? "Edit Product Category" : "New Product Category"}>
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />{error}
          </div>
        )}
        <div className="space-y-1.5">
          <label htmlFor="pc-name" className="text-xs font-medium text-muted-foreground">
            Name <span className="text-destructive">*</span>
          </label>
          <Input id="pc-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Reagents" disabled={submitting} autoFocus />
        </div>
        <div className="space-y-1.5">
          <label htmlFor="pc-parent" className="text-xs font-medium text-muted-foreground">Parent Category</label>
          <select id="pc-parent" value={parentId} onChange={(e) => setParentId(e.target.value)} disabled={submitting} className={inputClass}>
            <option value="">— None (top level) —</option>
            {parentOptions.map((r) => (
              <option key={r.id} value={r.id}>{r.complete_name ?? r.name}</option>
            ))}
          </select>
        </div>

        {/* Odoo groups Costing Method and Inventory Valuation together under
            "Logistics", above the accounts one of them controls. */}
        <div className="space-y-3 border-t border-border pt-4">
          <h3 className="text-xs font-semibold text-foreground">Logistics</h3>

          <div className="space-y-1.5">
            <label htmlFor="pc-cost" className="text-xs font-medium text-muted-foreground">
              Costing Method
            </label>
            <select
              id="pc-cost"
              value={costMethod}
              onChange={(e) => setCostMethod(e.target.value as CostMethod)}
              disabled={submitting}
              className={inputClass}
            >
              <option value="standard">Standard Price</option>
              <option value="average">Average Cost (AVCO)</option>
            </select>
            <p className="text-[11px] text-muted-foreground">
              What new products here start on. Changing it later does not
              re-cost the products already in this category.
            </p>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="pc-valuation" className="text-xs font-medium text-muted-foreground">
              Inventory Valuation
            </label>
            <select
              id="pc-valuation"
              value={valuation}
              onChange={(e) =>
                setValuation(e.target.value as "manual" | "automated")
              }
              disabled={submitting}
              className={inputClass}
            >
              <option value="manual">Manual</option>
              <option value="automated">Automated</option>
            </select>
            <p className="text-[11px] text-muted-foreground">
              {valuation === "automated"
                ? "Every validated movement posts a journal entry as it happens."
                : "Stock moves, but nothing posts to the ledger. Value is journalled periodically by hand."}
            </p>
          </div>

          {/* NAP-208. One number for every product is wrong in both
              directions: 30 days is late for a reagent and pure noise for a
              box of gloves. Blank inherits, which is what every category
              starts on.

              Shown only where it can do something. Only a product tracked by
              batch or serial can carry an expiry date, so on a category
              holding none — and on every brand-new category, which holds
              nothing at all — this is a field answering a question nobody in
              it can ask. It appears when the category has something to warn
              about, and stays on if somebody has already set a number, so a
              value can never go invisible. */}
          {(showHorizon || horizon.trim() !== "") && (
          <div className="space-y-1.5">
            <label htmlFor="pc-horizon" className="text-xs font-medium text-muted-foreground">
              Expiry warning
            </label>
            <div className="flex items-center gap-2">
              <Input
                id="pc-horizon"
                type="number"
                min={0}
                max={3650}
                value={horizon}
                onChange={(e) => setHorizon(e.target.value)}
                placeholder="Inherit"
                disabled={submitting}
                className="w-32"
              />
              <span className="text-xs text-muted-foreground">
                days before a batch expires
              </span>
            </div>
            <p className="text-[11px] text-muted-foreground">
              {horizon.trim() === "" ? (
                <>
                  Leave blank to inherit
                  {initial
                    ? ` — currently ${initial.effective_expiry_horizon_days} days, from the parent category or the company default.`
                    : " from the parent category, then the company default."}
                </>
              ) : (
                "Batches in this category appear on the daily digest and the overview card this many days before they expire."
              )}
            </p>
          </div>
          )}
        </div>

        {/* The five stock accounts are NOT on this form.
        
            They are filled from the chart of accounts automatically and are
            right almost always. The person creating a product category is
            naming a family of products; they are not choosing a general
            ledger account, would mostly not recognise one, and a wrong pick
            here surfaces weeks later as a receipt that will not validate.
        
            Nothing is lost by their absence — `_apply_category_valuation` on
            the server fills every blank from the seeded chart when valuation
            is turned on, which is the same result this group produced when it
            was left alone, which was almost every time.
        
            The one state that mattered — a chart with no matching account —
            still cannot pass silently: the server refuses the first posting
            and names the category. If that starts happening, this group comes
            back for an accountant, not for the person naming categories. */}

        <div className="flex justify-end gap-2 border-t border-border pt-4">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>Cancel</Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {initial ? "Save Changes" : "Create Category"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function DeleteModal({
  open, onClose, item, onDeleted,
}: {
  open: boolean;
  onClose: () => void;
  item: ProductCategory | null;
  onDeleted: (id: string) => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (open) setError(null); }, [open]);

  async function handleDelete() {
    if (!item) return;
    setDeleting(true);
    try {
      await deleteProductCategory(item.id);
      onDeleted(item.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete category.");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Delete Product Category">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />{error}
          </div>
        )}
        <p className="text-sm text-muted-foreground">
          Delete <span className="font-semibold text-foreground">{item?.complete_name ?? item?.name}</span>?
          Categories with products or children cannot be deleted. This cannot be undone.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={deleting}>Cancel</Button>
          <Button size="sm" className="bg-destructive hover:bg-destructive/90" onClick={handleDelete} disabled={deleting}>
            {deleting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}Delete
          </Button>
        </div>
      </div>
    </Modal>
  );
}

export default function ProductCategoriesPage() {
  const perms = useAppPermissions("products");
  const [rows, setRows] = useState<ProductCategory[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<ProductCategory | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ProductCategory | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true); setError(null);
      try {
        const items = await fetchProductCategories();
        if (!cancelled) setRows(items);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load categories.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const filtered = useMemo(() => {
    const q = search.toLowerCase();
    return q ? rows.filter((r) => (r.complete_name ?? r.name).toLowerCase().includes(q)) : rows;
  }, [rows, search]);

  function handleSaved(c: ProductCategory) {
    setRows((prev) => {
      const idx = prev.findIndex((r) => r.id === c.id);
      const next = idx >= 0 ? prev.map((r) => (r.id === c.id ? c : r)) : [...prev, c];
      return next.sort((a, b) => (a.complete_name ?? a.name).localeCompare(b.complete_name ?? b.name));
    });
    setShowCreate(false); setEditTarget(null);
  }
  function handleDeleted(id: string) {
    setRows((prev) => prev.filter((r) => r.id !== id));
    setDeleteTarget(null);
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB]} current="Product Categories" />
        {perms.canCreate && (
          <PrimaryButton onClick={() => setShowCreate(true)}>
            <Plus className="size-3.5" />New Category
          </PrimaryButton>
        )}
      </div>

      <div className="flex-1 overflow-auto">
        {error && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />{error}
          </div>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-card px-4 py-2.5">
          <div className="relative max-w-xs w-full">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search categories…" className="h-8 rounded-md border-transparent bg-muted/70 pl-8 text-sm focus:bg-card" />
          </div>
          {!loading && <p className="text-xs text-muted-foreground shrink-0">{filtered.length} of {rows.length}</p>}
        </div>

        <div className="overflow-x-auto border-t border-border">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40">
                <th className="text-left px-4 py-2.5 text-[13px] font-normal text-muted-foreground">Category</th>
                <th className="text-left px-4 py-2.5 text-[13px] font-normal text-muted-foreground">Costing</th>
                <th className="text-left px-4 py-2.5 text-[13px] font-normal text-muted-foreground">Valuation</th>
                <th className="text-left px-4 py-2.5 text-[13px] font-normal text-muted-foreground">Products</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={3} className="px-4 py-10 text-center text-muted-foreground"><Loader2 className="size-5 animate-spin inline" /></td></tr>
              ) : filtered.map((row) => (
                <tr key={row.id} className="border-b border-border last:border-0 hover:bg-muted/30 transition-colors">
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2.5">
                      <div className="flex items-center justify-center size-7 rounded-lg bg-muted shrink-0"><FolderTree className="size-3.5 text-muted-foreground" /></div>
                      <span className="font-medium text-foreground">{row.complete_name ?? row.name}</span>
                    </div>
                  </td>
                  <td className="px-4 py-3 text-[13px] text-muted-foreground">
                    {row.cost_method === "average" ? "Average Cost" : "Standard Price"}
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={cn(
                        "rounded-md px-1.5 py-0.5 text-xs font-medium",
                        row.stock_valuation
                          ? "bg-blue-500/10 text-blue-600 dark:text-blue-400"
                          : "bg-muted text-muted-foreground",
                      )}
                    >
                      {row.stock_valuation ? "Automated" : "Manual"}
                    </span>
                  </td>
                  {/* The number leads somewhere (NAP-220). It was a fact you
                      could read and not act on: "Products: 12" with no way to
                      see which twelve. The list it opens filters on the same
                      subtree this count is over, so the two agree.

                      A link only when there is something behind it — a zero
                      that opens an empty list teaches people the numbers
                      lie. */}
                  <td className="px-4 py-3 text-muted-foreground">
                    {row.product_count > 0 ? (
                      <Link
                        href={`/inventory?tab=products&categ_id=${row.id}`}
                        className="text-blue-600 hover:underline dark:text-blue-400"
                      >
                        {row.product_count}
                      </Link>
                    ) : (
                      row.product_count
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center justify-end gap-1.5">
                      {perms.canUpdate && (
                        <Button variant="ghost" size="sm" className="h-7 w-7 p-0" onClick={() => setEditTarget(row)} title="Edit"><Pencil className="size-3.5" /></Button>
                      )}
                      {perms.canDelete && (
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-7 w-7 p-0 hover:text-destructive hover:bg-destructive/5"
                          onClick={() => setDeleteTarget(row)}
                          // Greyed for the same reason the server refuses, and
                          // says which one — a disabled button with no
                          // explanation is worse than the 409 it prevents.
                          disabled={
                            row.direct_product_count > 0 || row.child_count > 0
                          }
                          title={
                            row.child_count > 0
                              ? `Has ${row.child_count} categor${row.child_count === 1 ? "y" : "ies"} beneath it`
                              : row.direct_product_count > 0
                                ? `Still holds ${row.direct_product_count} product${row.direct_product_count === 1 ? "" : "s"}`
                                : "Delete"
                          }
                        >
                          <Trash2 className="size-3.5" />
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!loading && filtered.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
              <FolderTree className="size-10 text-primary/20" />
              <p className="text-sm font-medium text-foreground">{search ? `No results for "${search}"` : "No product categories yet."}</p>
            </div>
          )}
        </div>
      </div>

      <CategoryModal open={showCreate || editTarget !== null} onClose={() => { setShowCreate(false); setEditTarget(null); }} initial={editTarget} allRows={rows} onSaved={handleSaved} />
      <DeleteModal open={deleteTarget !== null} onClose={() => setDeleteTarget(null)} item={deleteTarget} onDeleted={handleDeleted} />
    </div>
  );
}
