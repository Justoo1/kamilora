"use client";

import { useState, useEffect, useMemo } from "react";
import {
  Search,
  Plus,
  Pencil,
  Trash2,
  AlertCircle,
  AlertTriangle,
  ChevronRight,
  Loader2,
  Scale,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Breadcrumbs, PrimaryButton } from "@/components/erp";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";
import {
  fetchUoMs,
  fetchUoMCategories,
  createUoM,
  updateUoM,
  deleteUoM,
  createUoMCategory,
  updateUoMCategory,
  deleteUoMCategory,
  formatUomDecimal,
  type UoM,
  type UoMCategory,
  type UoMType,
  type UoMCreatePayload,
} from "@/lib/products";
import { INVENTORY_CRUMB, UOM_CRUMB } from "@/lib/inventory-crumbs";

/**
 * Units of measure, one category at a time.
 *
 * Categories and units used to be two screens. A category was created with a
 * name and nothing else, and its first unit had to be made on the other screen
 * as its reference unit — which nothing said, so the first attempt at any other
 * unit was refused with "record the reference unit first". A new category did
 * not even appear on the units screen until it had a unit.
 *
 * So each category is a section here, headed by its base unit, and a category
 * is created WITH its base unit (the server requires both). A unit is added
 * from inside its category, measured against a base unit the form names.
 */

const inputClass =
  "w-full rounded-lg border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-50";
const labelClass = "text-xs font-medium text-muted-foreground";

/** A size or a rounding is never below zero, so the minus key does nothing.
 *  A pasted negative still gets through, and is refused on save. */
function blockMinus(e: React.KeyboardEvent<HTMLInputElement>) {
  if (e.key === "-") e.preventDefault();
}

const ROUNDING_HELP =
  "The smallest step a quantity in this unit is kept to after converting: 0.01 keeps two decimals, 1 whole numbers only.";

/** What one of this unit is, in its base unit's name. */
function sizeOf(u: UoM, base: UoM | undefined): string {
  if (u.uom_type === "reference") return "Base unit";
  const baseName = base?.name ?? "base unit";
  if (u.uom_type === "bigger") {
    return `1 ${u.name} = ${formatUomDecimal(u.factor_inv)} ${baseName}`;
  }
  return `${formatUomDecimal(u.factor)} ${u.name} = 1 ${baseName}`;
}

/** The ratio, asked as the question it answers, in the units' own names.
 *
 *  "Ratio" on its own left people guessing which way round it went — the
 *  placeholder said "reference units per 1 of this unit", which only helps
 *  someone who already knows what the reference unit is. */
function ratioQuestion(type: UoMType, unitName: string, baseName: string | undefined) {
  const unit = unitName.trim();
  if (type === "bigger") {
    return `How many ${baseName ?? "base units"} are in one ${unit || "of this unit"}?`;
  }
  if (type === "smaller") {
    return `How many ${unit || "of this unit"} make one ${baseName ?? "base unit"}?`;
  }
  return "Ratio";
}

// Map the single "ratio" field to factor / factor_inv per backend _resolve_factor.
function buildPayload(args: {
  categoryId: string;
  name: string;
  type: UoMType;
  ratio: string;
  rounding: string;
}): UoMCreatePayload {
  const base: UoMCreatePayload = {
    category_id: args.categoryId,
    name: args.name.trim(),
    uom_type: args.type,
    rounding: args.rounding || "0.01",
  };
  if (args.type === "smaller") base.factor = args.ratio;
  else if (args.type === "bigger") base.factor_inv = args.ratio;
  // reference: neither — backend forces factor = 1
  return base;
}

/** Base unit first, then the rest from smallest to largest. */
function ordered(units: UoM[]): UoM[] {
  return [...units].sort((a, b) => {
    if (a.uom_type === "reference") return -1;
    if (b.uom_type === "reference") return 1;
    return Number(a.factor_inv) - Number(b.factor_inv);
  });
}

function ErrorNote({ message }: { message: string }) {
  return (
    <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
      <AlertCircle className="size-3.5 shrink-0" />
      {message}
    </div>
  );
}

function CategoryModal({
  open, onClose, initial, onSaved,
}: {
  open: boolean;
  onClose: () => void;
  initial: UoMCategory | null;
  onSaved: (saved: UoMCategory) => void;
}) {
  const [name, setName] = useState("");
  const [active, setActive] = useState(true);
  const [baseName, setBaseName] = useState("");
  const [rounding, setRounding] = useState("0.01");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setActive(initial?.active ?? true);
      setBaseName("");
      setRounding("0.01");
      setError(null);
    }
  }, [open, initial]);

  async function handleSubmit() {
    if (!name.trim()) { setError("Name is required."); return; }
    if (!initial && !baseName.trim()) { setError("The base unit needs a name."); return; }
    if (!initial && !(Number(rounding) > 0)) {
      setError("Rounding must be greater than zero."); return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const saved = initial
        ? await updateUoMCategory(initial.id, { name: name.trim(), active })
        : await createUoMCategory({
            name: name.trim(),
            reference_uom: { name: baseName.trim(), rounding },
          });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save category.");
    } finally {
      setSubmitting(false);
    }
  }

  const categoryLabel = name.trim() || "this category";

  return (
    <Modal open={open} onClose={onClose} title={initial ? "Edit Unit Category" : "New Unit Category"}>
      <div className="space-y-4">
        {error && <ErrorNote message={error} />}
        <div className="space-y-1.5">
          <label htmlFor="uom-category-name" className={labelClass}>
            Category name <span className="text-destructive">*</span>
          </label>
          <Input id="uom-category-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Weight" disabled={submitting} autoFocus />
        </div>

        {initial ? (
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} disabled={submitting} />
            Active
          </label>
        ) : (
          <div className="space-y-3 rounded-lg border border-border bg-muted/30 p-3">
            <div>
              <p className="text-sm font-medium text-foreground">Its base unit</p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">
                Every other unit in {categoryLabel} is measured against this one — pick the unit you count
                stock in, like kg for Weight. It can be renamed later, but not swapped for another.
              </p>
            </div>
            <div className="space-y-1.5">
              <label htmlFor="uom-base-name" className={labelClass}>
                Base unit name <span className="text-destructive">*</span>
              </label>
              <Input id="uom-base-name" value={baseName} onChange={(e) => setBaseName(e.target.value)} placeholder="e.g. kg" disabled={submitting} />
            </div>
            <div className="space-y-1.5">
              <label htmlFor="uom-base-rounding" className={labelClass}>Rounding</label>
              <Input id="uom-base-rounding" type="number" step="any" min="0" onKeyDown={blockMinus} value={rounding} onChange={(e) => setRounding(e.target.value)} disabled={submitting} />
              <p className="text-[11px] text-muted-foreground">{ROUNDING_HELP}</p>
            </div>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-1">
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

/** Add or edit one unit, always inside a known category. */
function UnitModal({
  open, onClose, category, base, initial, onSaved,
}: {
  open: boolean;
  onClose: () => void;
  category: UoMCategory | null;
  base: UoM | undefined;
  initial: UoM | null;
  onSaved: () => void;
}) {
  /* The only time a unit is the base is when it already is one, or when an
     older category has none yet. Otherwise Reference is not offered at all —
     it used to be the default, and wrong for every unit after the first. */
  const isBase = initial ? initial.uom_type === "reference" : !base;
  const [name, setName] = useState("");
  const [type, setType] = useState<UoMType>("bigger");
  const [ratio, setRatio] = useState("");
  const [rounding, setRounding] = useState("0.01");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setType(isBase ? "reference" : initial?.uom_type ?? "bigger");
      setRounding(initial ? formatUomDecimal(initial.rounding) : "0.01");
      setRatio(
        initial?.uom_type === "bigger"
          ? formatUomDecimal(initial.factor_inv)
          : initial?.uom_type === "smaller"
            ? formatUomDecimal(initial.factor)
            : "",
      );
      setError(null);
    }
  }, [open, initial, isBase]);

  if (!category) return null;

  async function handleSubmit() {
    if (!category) return;
    if (!name.trim()) { setError("Name is required."); return; }
    if (!(Number(rounding) > 0)) { setError("Rounding must be greater than zero."); return; }
    if (type !== "reference" && !(Number(ratio) > 0)) {
      setError("Enter how many — a number greater than zero."); return;
    }
    setSubmitting(true);
    setError(null);
    const payload = buildPayload({ categoryId: category.id, name, type, ratio, rounding });
    try {
      if (initial) await updateUoM(initial.id, payload);
      else await createUoM(payload);
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save unit.");
    } finally {
      setSubmitting(false);
    }
  }

  const unitName = name.trim() || "this unit";
  const preview =
    type !== "reference" && Number(ratio) > 0 && base
      ? type === "bigger"
        ? `1 ${unitName} = ${ratio} ${base.name}`
        : `${ratio} ${unitName} = 1 ${base.name}`
      : null;
  const title = initial
    ? `Edit ${initial.name}`
    : isBase
      ? `Set the base unit of ${category.name}`
      : `Add a unit to ${category.name}`;

  return (
    <Modal open={open} onClose={onClose} title={title}>
      <div className="space-y-4">
        {error && <ErrorNote message={error} />}
        <div className="space-y-1.5">
          <label htmlFor="uom-name" className={labelClass}>
            Name <span className="text-destructive">*</span>
          </label>
          <Input id="uom-name" value={name} onChange={(e) => setName(e.target.value)} placeholder={isBase ? "e.g. kg" : "e.g. g"} disabled={submitting} autoFocus />
        </div>

        {isBase ? (
          <p className="rounded-lg border border-border bg-muted/30 px-3 py-2 text-[11px] text-muted-foreground">
            {unitName} is the base unit of {category.name}: every other unit in it is measured against
            this one, so it is always 1 of itself.
          </p>
        ) : (
          <>
            <div className="space-y-1.5">
              <label htmlFor="uom-type" className={labelClass}>Compared with {base?.name}</label>
              <select id="uom-type" value={type} onChange={(e) => setType(e.target.value as UoMType)} disabled={submitting} className={inputClass}>
                <option value="bigger">Bigger than {base?.name}</option>
                <option value="smaller">Smaller than {base?.name}</option>
              </select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor="uom-ratio" className={labelClass}>
                {ratioQuestion(type, name, base?.name)}
              </label>
              <Input
                id="uom-ratio" type="number" step="any" min="0" onKeyDown={blockMinus}
                value={ratio}
                onChange={(e) => setRatio(e.target.value)}
                disabled={submitting}
              />
              <p className="text-[11px] text-muted-foreground">
                {preview ??
                  (type === "bigger"
                    ? "e.g. one dozen holds 12 units → enter 12."
                    : "e.g. 1000 g make one kg → enter 1000.")}
              </p>
            </div>
          </>
        )}

        <div className="space-y-1.5">
          <label htmlFor="uom-rounding" className={labelClass}>Rounding</label>
          <Input id="uom-rounding" type="number" step="any" min="0" onKeyDown={blockMinus} value={rounding} onChange={(e) => setRounding(e.target.value)} disabled={submitting} />
          <p className="text-[11px] text-muted-foreground">{ROUNDING_HELP}</p>
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>Cancel</Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {initial ? "Save Changes" : isBase ? "Set Base Unit" : "Add Unit"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function ConfirmDelete({
  open, onClose, title, message, onConfirm,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  message: React.ReactNode;
  onConfirm: () => Promise<void>;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (open) setError(null); }, [open]);

  async function handleDelete() {
    setDeleting(true);
    try {
      await onConfirm();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete.");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={title}>
      <div className="space-y-4">
        {error && <ErrorNote message={error} />}
        <p className="text-sm text-muted-foreground">{message}</p>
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

type UnitDialog = { category: UoMCategory; unit: UoM | null };

export default function UoMPage() {
  const perms = useAppPermissions("products");
  const [uoms, setUoms] = useState<UoM[]>([]);
  const [categories, setCategories] = useState<UoMCategory[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [categoryDialog, setCategoryDialog] = useState<{ category: UoMCategory | null } | null>(null);
  const [unitDialog, setUnitDialog] = useState<UnitDialog | null>(null);
  const [deleteCategory, setDeleteCategory] = useState<UoMCategory | null>(null);
  const [deleteUnit, setDeleteUnit] = useState<UoM | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  /* Folded by default. With every unit of every category open the screen was a
     long run of tables to scroll past to reach the one wanted. A search opens
     whatever it matches, so a hit is never folded away. */
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const searching = search.trim().length > 0;
  const isOpen = (id: string) => searching || expanded.has(id);

  function toggle(id: string) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }
  function expand(id: string) {
    setExpanded((prev) => new Set(prev).add(id));
  }

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true); setError(null);
      try {
        const [cats, page] = await Promise.all([
          fetchUoMCategories({ include_archived: true }),
          fetchUoMs(),
        ]);
        if (!cancelled) { setCategories(cats); setUoms(page.items); }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load units.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [reloadKey]);

  /* Reloaded from the server after every change rather than patched in place:
     creating a category also creates its base unit, and the two lists have to
     agree about that. There are a few dozen rows, so a refetch is cheap. */
  function reload() {
    setCategoryDialog(null); setUnitDialog(null);
    setDeleteCategory(null); setDeleteUnit(null);
    setReloadKey((k) => k + 1);
  }

  const sections = useMemo(() => {
    const q = search.trim().toLowerCase();
    const byCategory = new Map<string, UoM[]>();
    for (const u of uoms) {
      byCategory.set(u.category_id, [...(byCategory.get(u.category_id) ?? []), u]);
    }
    return [...categories]
      .sort((a, b) => Number(b.active) - Number(a.active) || a.name.localeCompare(b.name))
      .map((category) => {
        const units = ordered(byCategory.get(category.id) ?? []);
        const base = units.find((u) => u.uom_type === "reference");
        const shown =
          !q || category.name.toLowerCase().includes(q)
            ? units
            : units.filter((u) => u.name.toLowerCase().includes(q));
        return { category, units, base, shown };
      })
      .filter((s) => !q || s.shown.length > 0 || s.category.name.toLowerCase().includes(q));
  }, [categories, uoms, search]);

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB, UOM_CRUMB]} current="Units of Measure" />
        {perms.canCreate && (
          <PrimaryButton onClick={() => setCategoryDialog({ category: null })}>
            <Plus className="size-3.5" />
            New Category
          </PrimaryButton>
        )}
      </div>

      {/* `relative` so the tables' sr-only labels (position: absolute) are
          held inside this scroller. Without it they escaped to the page and
          stretched it, giving the screen a second scroll. */}
      <div className="relative flex-1 overflow-auto">
        {error && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />{error}
          </div>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-card px-6 py-2.5">
          <div className="relative max-w-xs w-full">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search categories or units…" className="h-8 rounded-md border-transparent bg-muted/70 pl-8 text-sm focus:bg-card" />
          </div>
          {!loading && (
            <div className="flex shrink-0 items-center gap-3">
              <p className="text-xs text-muted-foreground">
                {categories.length} categories · {uoms.length} units
              </p>
              {sections.length > 0 && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 px-2 text-xs"
                  disabled={searching}
                  onClick={() =>
                    setExpanded(
                      sections.every((sec) => expanded.has(sec.category.id))
                        ? new Set()
                        : new Set(sections.map((sec) => sec.category.id)),
                    )
                  }
                >
                  {sections.every((sec) => isOpen(sec.category.id)) ? "Collapse all" : "Expand all"}
                </Button>
              )}
            </div>
          )}
        </div>

        {loading ? (
          <div className="py-10 text-center text-muted-foreground"><Loader2 className="size-5 animate-spin inline" /></div>
        ) : sections.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
            <Scale className="size-10 text-primary/20" />
            <p className="text-sm font-medium text-foreground">{search ? `No results for "${search}"` : "No unit categories yet."}</p>
          </div>
        ) : (
          /* Inset to `mx-6` like every other config screen, and every table on
             one fixed grid so the columns line up from one category to the
             next instead of each table sizing itself. */
          <div className="mx-6 my-5 space-y-3">
            {sections.map(({ category, units, base, shown }) => {
              const open = isOpen(category.id);
              const bodyId = `uom-units-${category.id}`;
              return (
                <section
                  key={category.id}
                  aria-labelledby={`uom-cat-${category.id}`}
                  className={cn("overflow-hidden rounded-xl border border-border bg-card", !category.active && "opacity-70")}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
                    <h2 className="min-w-0 flex-1">
                      <button
                        type="button"
                        onClick={() => toggle(category.id)}
                        disabled={searching}
                        aria-expanded={open}
                        aria-controls={bodyId}
                        className="flex w-full min-w-0 flex-wrap items-center gap-2 text-left disabled:cursor-default"
                      >
                        <ChevronRight aria-hidden="true" className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-90")} />
                        <span id={`uom-cat-${category.id}`} className="text-sm font-semibold text-foreground">{category.name}</span>
                        {base ? (
                          <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-normal text-muted-foreground">
                            Base unit: <span className="font-medium text-foreground">{base.name}</span>
                          </span>
                        ) : (
                          <span className="rounded-full bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-700 dark:text-amber-400">
                            No base unit
                          </span>
                        )}
                        {!category.active && (
                          <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-normal text-muted-foreground">Archived</span>
                        )}
                        <span className="text-[11px] font-normal text-muted-foreground">
                          {units.length} unit{units.length === 1 ? "" : "s"}
                        </span>
                      </button>
                    </h2>
                    <div className="flex items-center gap-1.5">
                      {perms.canCreate && base && category.active && (
                        <Button variant="outline" size="sm" className="h-7 gap-1 px-2 text-xs" onClick={() => setUnitDialog({ category, unit: null })}>
                          <Plus className="size-3.5" />Add unit
                        </Button>
                      )}
                      {perms.canUpdate && (
                        <Button variant="ghost" size="sm" className="h-7 w-7 p-0" onClick={() => setCategoryDialog({ category })} title={`Edit ${category.name}`} aria-label={`Edit ${category.name}`}><Pencil className="size-3.5" /></Button>
                      )}
                      {perms.canDelete && !category.is_seed && (
                        <Button variant="ghost" size="sm" className="h-7 w-7 p-0 hover:text-destructive hover:bg-destructive/5" onClick={() => setDeleteCategory(category)} title={`Delete ${category.name}`} aria-label={`Delete ${category.name}`}><Trash2 className="size-3.5" /></Button>
                      )}
                    </div>
                  </div>

                  {/* Outside the fold: it is the one thing to do next, so it is
                      shown whether or not the category is open. */}
                  {!base && (
                    <div className="mx-4 mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-xs text-foreground">
                      <span className="flex items-center gap-1.5">
                        <AlertTriangle className="size-3.5 shrink-0 text-amber-600" />
                        {category.name} has no base unit yet. Every other unit is measured against it, so set it first.
                      </span>
                      {perms.canCreate && (
                        <Button size="sm" className="h-7 px-2 text-xs" onClick={() => setUnitDialog({ category, unit: null })}>Set base unit</Button>
                      )}
                    </div>
                  )}

                  <div id={bodyId} hidden={!open || shown.length === 0}>
                    <div className="overflow-x-auto border-t border-border">
                        <table className="w-full min-w-[560px] table-fixed text-sm">
                          <colgroup>
                            <col className="w-[30%]" />
                            <col className="w-[40%]" />
                            <col className="w-[15%]" />
                            <col className="w-[15%]" />
                          </colgroup>
                          <thead>
                            <tr className="border-b border-border bg-muted/40">
                              <th className="text-left px-4 py-2.5 text-[13px] font-normal text-muted-foreground">Unit</th>
                              <th className="text-left px-4 py-2.5 text-[13px] font-normal text-muted-foreground">Size</th>
                              <th className="text-left px-4 py-2.5 text-[13px] font-normal text-muted-foreground">Rounding</th>
                              <th className="px-4 py-2.5"><span className="sr-only">Actions</span></th>
                            </tr>
                          </thead>
                          <tbody>
                            {shown.map((u) => (
                              <tr key={u.id} className="border-b border-border last:border-0 hover:bg-muted/30 transition-colors">
                                <td className="truncate px-4 py-3 font-medium text-foreground">{u.name}</td>
                                <td className="px-4 py-3 text-muted-foreground">
                                  {u.uom_type === "reference" ? (
                                    <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[11px] font-medium text-primary">Base unit</span>
                                  ) : (
                                    sizeOf(u, base)
                                  )}
                                </td>
                                <td className="px-4 py-3 text-muted-foreground">{formatUomDecimal(u.rounding)}</td>
                                <td className="px-4 py-3">
                                  <div className="flex items-center justify-end gap-1.5">
                                    {perms.canUpdate && (
                                      <Button variant="ghost" size="sm" className="h-7 w-7 p-0" onClick={() => setUnitDialog({ category, unit: u })} title={`Edit ${u.name}`} aria-label={`Edit ${u.name}`}><Pencil className="size-3.5" /></Button>
                                    )}
                                    {/* No delete on the base unit: it goes with its
                                        category, and the server refuses it alone. */}
                                    {perms.canDelete && !u.is_seed && u.uom_type !== "reference" && (
                                      <Button variant="ghost" size="sm" className="h-7 w-7 p-0 hover:text-destructive hover:bg-destructive/5" onClick={() => setDeleteUnit(u)} title={`Delete ${u.name}`} aria-label={`Delete ${u.name}`}><Trash2 className="size-3.5" /></Button>
                                    )}
                                  </div>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                    </div>
                    {units.length > shown.length && (
                      <p className="border-t border-border px-4 py-2 text-[11px] text-muted-foreground">
                        Showing {shown.length} of {units.length} units in {category.name}.
                      </p>
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </div>

      <CategoryModal
        open={categoryDialog !== null}
        onClose={() => setCategoryDialog(null)}
        initial={categoryDialog?.category ?? null}
        onSaved={(saved) => {
          expand(saved.id);
          reload();
        }}
      />
      <UnitModal
        open={unitDialog !== null}
        onClose={() => setUnitDialog(null)}
        category={unitDialog?.category ?? null}
        base={unitDialog ? sections.find((s) => s.category.id === unitDialog.category.id)?.base : undefined}
        initial={unitDialog?.unit ?? null}
        onSaved={() => {
          if (unitDialog) expand(unitDialog.category.id);
          reload();
        }}
      />
      <ConfirmDelete
        open={deleteUnit !== null}
        onClose={() => setDeleteUnit(null)}
        title="Delete Unit"
        message={
          <>
            Delete <span className="font-semibold text-foreground">{deleteUnit?.name}</span>? A unit that
            products or documents use cannot be deleted. This cannot be undone.
          </>
        }
        onConfirm={async () => {
          if (deleteUnit) await deleteUoM(deleteUnit.id);
          reload();
        }}
      />
      <ConfirmDelete
        open={deleteCategory !== null}
        onClose={() => setDeleteCategory(null)}
        title="Delete Unit Category"
        message={(() => {
          const count = uoms.filter((u) => u.category_id === deleteCategory?.id).length;
          return (
            <>
              Delete <span className="font-semibold text-foreground">{deleteCategory?.name}</span>
              {count > 0 ? ` and its ${count} unit${count === 1 ? "" : "s"}` : ""}? A category whose units
              products use cannot be deleted — archive it instead. This cannot be undone.
            </>
          );
        })()}
        onConfirm={async () => {
          if (deleteCategory) await deleteUoMCategory(deleteCategory.id);
          reload();
        }}
      />
    </div>
  );
}
