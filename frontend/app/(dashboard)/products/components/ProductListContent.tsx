"use client";

import { Fragment, useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsUpDown,
  ChevronUp,
  Columns3,
  Filter,
  Layers,
  LayoutGrid,
  LayoutList,
  Package,
  Plus,
  ScanLine,
  Upload,
} from "lucide-react";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchProductTemplateGroups,
  fetchProductCategories,
  fetchProductTemplates,
  type ProductTemplate,
  type FetchProductTemplatesParams,
  type ProductGrouping,
  type ProductType,
} from "@/lib/products";
import { ScanBox } from "@/components/shared/ScanBox";
import {
  FilterBar,
  GhostButton,
  FilterInput,
  PageHeader,
  PageSizeChips,
  Pager,
  PrimaryButton,
  Th,
} from "@/components/erp";
import type { ScanResult } from "@/lib/inventory";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { cn } from "@/lib/utils";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

const TYPE_COLORS: Record<ProductType, string> = {
  service: "bg-blue-100 dark:bg-blue-900 text-blue-700 dark:text-blue-300",
  consu: "bg-amber-100 dark:bg-amber-900 text-amber-700 dark:text-amber-300",
};

const TYPE_LABELS: Record<ProductType, string> = {
  service: "Service",
  consu: "Consumable",
};

/** The reference list offers 20/100/500/2500. Ours are smaller because our
 *  rows are taller and the API caps a page at 100. */
const PAGE_SIZES = [25, 50, 100];

type SortKey = "name" | "list_price" | "cost" | "type" | "category";
type GroupBy = "none" | "category" | "type";
type ViewMode = "list" | "card";
type Align = "left" | "right" | "center";


function formatPrice(value: string, currency: string) {
  return `${parseFloat(value).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} ${currency}`;
}

const alignCls: Record<Align, string> = {
  left: "text-left",
  right: "text-right",
  center: "text-center",
};

type ColumnDef = {
  id: string;
  label: string;
  align?: Align;
  always?: boolean; // Product name — never removable
  defaultOn?: boolean;
  disabled?: boolean; // future column, not selectable yet
  hint?: string;
  sortKey?: SortKey; // clickable-sortable header (backend-supported columns only)
  render: (
    t: ProductTemplate,
    ctx: { categoryOf: (t: ProductTemplate) => string },
  ) => React.ReactNode;
};

/** Trim trailing zeros so 14.000000 reads as 14, but 2.5 stays 2.5. */
function formatQty(value: string | null | undefined): string {
  const n = Number(value ?? 0);
  if (!Number.isFinite(n)) return "0";
  return String(Number(n.toFixed(6)));
}

function typeBadge(t: ProductTemplate) {
  return (
    <span
      className={`rounded-full px-2 py-0.5 text-xs font-medium ${TYPE_COLORS[t.type]}`}
    >
      {TYPE_LABELS[t.type]}
    </span>
  );
}

const COLUMNS: ColumnDef[] = [
  {
    id: "name",
    label: "Product",
    always: true,
    sortKey: "name",
    /* `display_name` prefixes the internal reference — "[PT-200] Pipette Tips".
       That reads as part of the name in a Product column, and it made every row
       start with a code instead of the word being scanned for. The reference is
       still here, in a column of its own. */
    render: (t) => (
      <span className="font-medium text-foreground">{t.name}</span>
    ),
  },
  {
    id: "default_code",
    label: "Reference",
    // On by default: it is not new information, it is information moving out of
    // the Product column, and dropping it would be a loss.
    defaultOn: true,
    // No reference of our own: the preferred vendor's code, named for the
    // vendor and in italics, so it is never read as ours.
    render: (t) =>
      t.default_code ? (
        <span className="font-mono text-xs text-muted-foreground">{t.default_code}</span>
      ) : t.vendor_reference ? (
        <span className="text-xs italic text-muted-foreground" title="Vendor's code">
          {t.vendor_reference}
        </span>
      ) : (
        <span className="font-mono text-xs text-muted-foreground">—</span>
      ),
  },
  {
    id: "list_price",
    label: "Sales Price",
    align: "right",
    sortKey: "list_price",
    render: (t) => (
      <span className="font-medium text-foreground">
        {formatPrice(t.list_price, t.currency)}
      </span>
    ),
  },
  {
    id: "standard_price",
    label: "Cost",
    align: "right",
    defaultOn: true,
    sortKey: "cost",
    // Backend masks standard_price to null when the caller lacks read_cost.
    render: (t) => (
      <span className="text-foreground">
        {t.standard_price != null
          ? formatPrice(String(t.standard_price), t.currency)
          : "—"}
      </span>
    ),
  },
  {
    id: "type",
    label: "Product Type",
    sortKey: "type",
    render: (t) => typeBadge(t),
  },
  {
    id: "category",
    label: "Product Category",
    sortKey: "category",
    render: (t, { categoryOf }) => (
      <span className="text-muted-foreground">{categoryOf(t)}</span>
    ),
  },
  {
    id: "barcode",
    label: "Barcode",
    render: (t) => (
      <span className="font-mono text-xs text-muted-foreground">
        {t.barcode ?? "—"}
      </span>
    ),
  },
  {
    id: "variants",
    label: "Variants",
    align: "center",
    render: (t) =>
      t.product_variant_count > 1 ? (
        <span className="rounded-full bg-violet-100 px-2 py-0.5 text-xs font-medium text-violet-700 dark:bg-violet-900 dark:text-violet-300">
          {t.product_variant_count} variants
        </span>
      ) : (
        <span className="text-xs text-muted-foreground">—</span>
      ),
  },
  // Future columns — need a responsible field / the Inventory module.
  {
    id: "responsible",
    label: "Responsible",
    disabled: true,
    hint: "needs Inventory",
    render: () => "—",
  },
  // Bound to real quants as of NAP-132. Untracked products have no quants at
  // all, so they show a dash rather than a misleading 0.
  {
    id: "qty_on_hand",
    label: "Quantity on Hand",
    align: "right",
    defaultOn: true,
    render: (t) =>
      t.is_storable ? (
        <span className="tabular-nums">{formatQty(t.qty_available)}</span>
      ) : (
        <span className="text-xs text-muted-foreground">—</span>
      ),
  },
  {
    id: "forecast_qty",
    label: "Forecasted Quantity",
    align: "right",
    render: (t) =>
      t.is_storable ? (
        <span className="tabular-nums">{formatQty(t.virtual_available)}</span>
      ) : (
        <span className="text-xs text-muted-foreground">—</span>
      ),
  },
];

/* Product, Reference, Cost and Quantity on Hand by default; the rest under
   Columns (Nii, 2026-10-22). Saved choices moved to a new key so everyone
   starts from these once, whatever they had picked before. */
const COLS_KEY = "kamilora_products_cols_v2";

const DEFAULT_COLS = COLUMNS.filter((c) => c.always || c.defaultOn).map(
  (c) => c.id,
);
const SELECTABLE = COLUMNS.filter((c) => !c.always);

/**
 * The products under one open heading of the grouped list, a page at a time.
 *
 * Its own query and its own page: a heading with four hundred products pages
 * through them in place, and a heading with three shows three and no pager.
 * The rows come from the ordinary list endpoint narrowed with `group_by` and
 * `group_key`, the same rule that counted the heading.
 */
function GroupSection({
  view,
  params,
  groupBy,
  groupKey,
  count,
  size,
  colSpan,
  render,
}: {
  view: "list" | "card";
  params: FetchProductTemplatesParams;
  groupBy: ProductGrouping;
  groupKey: string;
  count: number;
  size: number;
  colSpan?: number;
  render: (template: ProductTemplate) => React.ReactNode;
}) {
  const [page, setPage] = useState(1);
  const sectionParams = {
    ...params,
    group_by: groupBy,
    group_key: groupKey,
    page,
    size,
  };
  const query = useQuery({
    queryKey: queryKeys.products.templates(sectionParams),
    queryFn: () => fetchProductTemplates(sectionParams),
    placeholderData: keepPreviousData,
  });
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? count;
  const pager =
    total > size ? (
      <Pager
        page={page}
        pages={query.data?.pages ?? 1}
        size={size}
        total={total}
        busy={query.isFetching}
        onPage={setPage}
        noun="products"
      />
    ) : null;

  if (view === "list") {
    if (query.isPending) {
      return (
        <tr>
          <td colSpan={colSpan} className="px-4 py-3">
            <div className="h-5 animate-pulse rounded bg-muted" />
          </td>
        </tr>
      );
    }
    return (
      <>
        {rows.map((t) => render(t))}
        {pager && (
          <tr>
            <td colSpan={colSpan} className="px-4 py-2">
              {pager}
            </td>
          </tr>
        )}
      </>
    );
  }

  if (query.isPending) {
    return <div className="h-32 animate-pulse rounded-xl bg-muted" />;
  }
  return (
    <>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {rows.map((t) => render(t))}
      </div>
      {pager}
    </>
  );
}

export function ProductListContent() {
  const router = useRouter();

  const [search, setSearch] = useState("");
  const [scanOpen, setScanOpen] = useState(false);

  /** Scan a box, open its product (NAP-190).
   *
   *  Navigating rather than filtering, unlike Inventory Adjustments: a product
   *  has exactly one page, so there is nothing to choose between. A batch label
   *  resolves to its product and opens the same page — the person holding the
   *  box wants the product either way.
   */
  async function onScan(result: ScanResult): Promise<string> {
    if (!result.product_tmpl_id) {
      throw new Error("Scan a product or a batch label, not a shelf.");
    }
    router.push(`/products/${result.product_tmpl_id}`);
    return `opening ${result.product_name ?? result.label}`;
  }
  // Filters (Odoo-style multi-select)
  const [fServices, setFServices] = useState(false); // type=service
  const [fProduct, setFProduct] = useState(false); // type=consu
  const [fArchived, setFArchived] = useState(false);
  // Sort string is the backend key with an optional "-" prefix for descending.
  const [sort, setSort] = useState<string>("name");
  const [groupBy, setGroupBy] = useState<GroupBy>("none");
  /* Which category to show, or empty for all (NAP-220).
     `fetchProductTemplates` has accepted `categ_id` since it was written and
     nothing ever passed it — a dead parameter and the reason "show me
     everything under Reagents" had no answer.

     Seeded from the URL so the count on the category screen can link straight
     into it, and so the resulting view is shareable. Read once as an initial
     value rather than held in sync: the select is the control after that, and
     rewriting the URL on every change would fight the tab param this page
     already carries. */
  const searchParams = useSearchParams();
  const [categoryId, setCategoryId] = useState(
    () => searchParams.get("categ_id") ?? "",
  );
  const [view, setView] = useState<ViewMode>(() => {
    if (typeof window === "undefined") return "list";
    try {
      const v = localStorage.getItem("kamilora_products_view");
      return v === "card" || v === "list" ? v : "list";
    } catch {
      return "list";
    }
  });
  const [enabledCols, setEnabledCols] = useState<Set<string>>(() => {
    if (typeof window === "undefined") return new Set(DEFAULT_COLS);
    try {
      localStorage.removeItem("kamilora_products_cols");
      const raw = localStorage.getItem(COLS_KEY);
      if (raw) {
        const ids = JSON.parse(raw) as string[];
        const valid = new Set(
          ids.filter((id) =>
            COLUMNS.some((c) => c.id === id && !c.disabled),
          ),
        );
        valid.add("name");
        return valid;
      }
    } catch {
      /* ignore */
    }
    return new Set(DEFAULT_COLS);
  });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(PAGE_SIZES[0]);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const selectView = (mode: ViewMode) => {
    setView(mode);
    try {
      localStorage.setItem("kamilora_products_view", mode);
    } catch {
      /* ignore */
    }
  };

  const sortDesc = sort.startsWith("-");
  const sortField = sortDesc ? sort.slice(1) : sort;
  // Click a sortable header: same column → flip direction, new column → ascending.
  const toggleSort = (key: SortKey) => {
    setSort(sortField === key ? (sortDesc ? key : `-${key}`) : key);
    setPage(1);
  };

  const toggleColumn = (id: string) =>
    setEnabledCols((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      next.add("name"); // always-on
      try {
        localStorage.setItem(COLS_KEY, JSON.stringify([...next]));
      } catch {
        /* ignore */
      }
      return next;
    });

  const activeColumns = COLUMNS.filter(
    (c) => !c.disabled && enabledCols.has(c.id),
  );

  // Services + Product both on/off ⇒ no type filter; exactly one ⇒ that type.
  const typeParam: ProductType | undefined =
    fServices && !fProduct
      ? "service"
      : fProduct && !fServices
        ? "consu"
        : undefined;

  // Asked of the server once typing settles — a request per keystroke would
  // query every prefix of the word and let the slowest answer win.
  const debouncedSearch = useDebouncedValue(search.trim(), 300);

  const filterParams = {
    q: debouncedSearch || undefined,
    type: typeParam,
    /* Can be Sold and Can be Purchased are gone. Almost every product is
       both, so neither ever removed a meaningful number of rows — two entries
       in a menu that did nothing anyone noticed.

       `archived_only`, not `include_archived`: the latter stops HIDING the
       archived ones, which showed every product plus the archived ones. A
       filter has to remove rows, not add them. */
    archived_only: fArchived || undefined,
    /* Brings the whole subtree, server-side. A parent category usually holds
       nothing directly, so an exact match would return empty and read as
       broken rather than as "look one level down" — and it would disagree
       with the count on the category screen, which is what people click. */
    categ_id: categoryId || undefined,
  };
  const baseParams = { ...filterParams, sort };

  const grouped = groupBy !== "none";

  const listParams = { ...baseParams, page, size: pageSize };
  const listQuery = useQuery({
    queryKey: queryKeys.products.templates(listParams),
    queryFn: () => fetchProductTemplates(listParams),
    // The current page stays on screen while the next one loads, so paging
    // and sorting update the table in place instead of flashing a skeleton.
    placeholderData: keepPreviousData,
    enabled: !grouped,
  });

  /* Grouped, the server counts each heading and nothing else; the products
     under a heading are paged by that heading's own section when it is opened.
     Grouping used to fetch every product in the catalogue — page after page —
     just to sort them into buckets here. */
  const groupsParams = {
    ...filterParams,
    by: (groupBy === "type" ? "type" : "category") as ProductGrouping,
  };
  const groupsQuery = useQuery({
    queryKey: queryKeys.products.templateGroups(groupsParams),
    queryFn: () => fetchProductTemplateGroups(groupsParams),
    placeholderData: keepPreviousData,
    enabled: grouped,
  });

  const isLoading = grouped ? groupsQuery.isLoading : listQuery.isLoading;
  const isError = grouped ? groupsQuery.isError : listQuery.isError;
  const templates: ProductTemplate[] = useMemo(
    () => listQuery.data?.items ?? [],
    [listQuery.data],
  );
  const totalCount = grouped
    ? (groupsQuery.data ?? []).reduce((sum, g) => sum + g.count, 0)
    : (listQuery.data?.total ?? 0);
  const totalPages = listQuery.data?.pages ?? 1;

  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.products.categories(),
    queryFn: () => fetchProductCategories(),
  });
  const categoryNames = useMemo(() => {
    const map = new Map<string, string>();
    for (const cat of categories) map.set(cat.id, cat.complete_name ?? cat.name);
    return map;
  }, [categories]);

  const categoryOf = (t: ProductTemplate) =>
    t.categ_id ? (categoryNames.get(t.categ_id) ?? "—") : "—";

  const activeFilterCount = [fServices, fProduct, fArchived, categoryId].filter(
    Boolean,
  ).length;

  const filterItems: { label: string; on: boolean; toggle: () => void }[] = [
    { label: "Services", on: fServices, toggle: () => setFServices((v) => !v) },
    { label: "Product", on: fProduct, toggle: () => setFProduct((v) => !v) },
    { label: "Archived", on: fArchived, toggle: () => setFArchived((v) => !v) },
  ];

  const groupOptions: { value: GroupBy; label: string }[] = [
    { value: "none", label: "None" },
    { value: "category", label: "Product Category" },
    { value: "type", label: "Product Type" },
  ];
  const groupLabel =
    groupBy === "none"
      ? "Group by"
      : `Grouped: ${groupBy === "category" ? "Category" : "Type"}`;

  /* The headings, as the server counted them. A type's key is the raw enum,
     so it is labelled here; a category arrives with its path. */
  const groups = useMemo(
    () =>
      (groupsQuery.data ?? [])
        .map((g) => ({
          ...g,
          label:
            groupBy === "type"
              ? (TYPE_LABELS[g.key as ProductType] ?? g.label)
              : g.label,
        }))
        .sort((a, b) => a.label.localeCompare(b.label)),
    [groupsQuery.data, groupBy],
  );

  /* A heading opens on demand, Odoo's way: a closed heading costs nothing but
     its count, so grouping a catalogue of any size draws at once. Keyed by the
     heading, so a heading stays open across a search that still contains it. */
  const toggleExpanded = (key: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  // A new search or filter is a new set of rows under each heading: its
  // sections remount and start again from their first page.
  const sectionKey = JSON.stringify({ ...baseParams, pageSize });

  const renderListRow = (template: ProductTemplate) => (
    <tr
      key={template.id}
      className="cursor-pointer hover:bg-muted/40"
      onClick={() => router.push(`/products/${template.id}`)}
    >
      {activeColumns.map((c) => (
        <td
          key={c.id}
          className={cn("px-4 py-2.5", alignCls[c.align ?? "left"])}
        >
          {c.render(template, { categoryOf })}
        </td>
      ))}
      <td className="px-4 py-2.5" />
    </tr>
  );

  const renderCard = (template: ProductTemplate) => (
    <button
      key={template.id}
      onClick={() => router.push(`/products/${template.id}`)}
      className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4 text-left shadow-sm transition-colors hover:border-primary/40 hover:bg-muted/20"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-muted">
          <Package className="h-5 w-5 text-muted-foreground" />
        </span>
        {typeBadge(template)}
      </div>
      <div className="min-w-0">
        <p className="truncate font-medium text-foreground">{template.name}</p>
        <p className="truncate text-xs text-muted-foreground">
          {(template.default_code ?? template.vendor_reference)
            ? `${template.default_code ?? template.vendor_reference} · ${categoryOf(template)}`
            : categoryOf(template)}
        </p>
      </div>
      <div className="flex items-center justify-between">
        <span className="font-medium text-foreground">
          {formatPrice(template.list_price, template.currency)}
        </span>
        {template.product_variant_count > 1 && (
          <span className="text-xs text-muted-foreground">
            {template.product_variant_count} variants
          </span>
        )}
      </div>
    </button>
  );

  // The reference bar has no outlined controls at all — everything is a filled
  // chip, so the row reads as one band rather than a strip of boxes.
  const triggerCls =
    "flex h-8 shrink-0 items-center gap-1.5 rounded-md bg-muted px-2.5 text-[13px] text-foreground hover:bg-muted/70 focus:outline-none";

  const groupHeaderButton = (g: {
    key: string;
    label: string;
    count: number;
  }) => (
    <button
      onClick={() => toggleExpanded(g.key)}
      aria-expanded={expanded.has(g.key)}
      className="flex items-center gap-2 text-sm font-medium text-foreground"
    >
      <ChevronRight
        className={cn(
          "h-4 w-4 text-muted-foreground transition-transform",
          expanded.has(g.key) && "rotate-90",
        )}
      />
      {g.label}
      <span className="text-xs font-normal text-muted-foreground">
        ({g.count})
      </span>
    </button>
  );

  return (
    <PermissionGate appId="products" action="read" fallback={<AccessDenied />}>
      <div className="flex min-h-full flex-col">
        <PageHeader
          crumbs={[INVENTORY_CRUMB]}
          title="Products"
          actions={
            <PermissionGate appId="products" action="create">
              <div className="flex items-center gap-2">
                {/* Beside New Product and gated the same way: an import is
                    that, many times over. */}
                <GhostButton onClick={() => router.push("/products/import")}>
                  <Upload className="size-3.5" />
                  Import
                </GhostButton>
                <PrimaryButton onClick={() => router.push("/products/new")}>
                  <Plus className="size-3.5" />
                  New Product
                </PrimaryButton>
              </div>
            </PermissionGate>
          }
        />

        {/* Filters sit in a band above the table, as one row of filled controls
            — not a toolbar floating over a card. */}
        <FilterBar>
          <FilterInput
            type="text"
            aria-label="Search products"
            placeholder="Search products…"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
          />

          {/* Folded away by default — this list is browsed with a mouse, and a
              permanent scan box would take the focus on every page load. */}
          <button
            type="button"
            onClick={() => setScanOpen((open) => !open)}
            aria-pressed={scanOpen}
            className={cn(
              "flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-[13px]",
              scanOpen
                ? "bg-foreground text-background"
                : "bg-muted text-foreground hover:bg-muted/70",
            )}
          >
            <ScanLine className="size-3.5" />
            Scan
          </button>

          {/* Filters */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button className={triggerCls}>
                <Filter className="h-4 w-4 text-muted-foreground" />
                Filters
                {activeFilterCount > 0 && (
                  <span className="rounded-full bg-primary px-1.5 py-0.5 text-[10px] font-semibold leading-none text-primary-foreground">
                    {activeFilterCount}
                  </span>
                )}
                <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-56">
              {filterItems.map((item) => (
                <DropdownMenuItem
                  key={item.label}
                  onSelect={(e) => {
                    e.preventDefault();
                    item.toggle();
                    setPage(1);
                  }}
                  className="flex items-center justify-between"
                >
                  <span>{item.label}</span>
                  {item.on && <Check className="h-4 w-4 text-primary" />}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Category (NAP-220). "Show me everything under Reagents" — the
              question the catalogue could not answer, because it could group
              by category but never narrow to one.

              A plain select rather than a menu of toggles: categories are a
              tree and there can be dozens, which is not a list to fold into
              the Filters dropdown beside three booleans.

              The count beside each name is the SUBTREE count, which is what
              the filter returns. Showing the direct count here would promise a
              different number from the one the list lands on. */}
          <select
            aria-label="Filter by product category"
            value={categoryId}
            onChange={(e) => {
              setCategoryId(e.target.value);
              setPage(1);
            }}
            disabled={categories.length === 0}
            className="h-8 shrink-0 rounded-md border border-border bg-card px-2 text-[13px] text-foreground"
          >
            <option value="">All categories</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {(c.complete_name ?? c.name) + ` (${c.product_count})`}
              </option>
            ))}
          </select>

          {/* Group by */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button className={triggerCls}>
                <Layers className="h-4 w-4 text-muted-foreground" />
                {groupLabel}
                <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-52">
              {groupOptions.map((opt, i) => (
                <Fragment key={opt.value}>
                  {i === 1 && <DropdownMenuSeparator />}
                  <DropdownMenuItem
                    onSelect={() => {
                      setGroupBy(opt.value);
                      setPage(1);
                    }}
                    className="flex items-center justify-between"
                  >
                    <span>{opt.label}</span>
                    {groupBy === opt.value && (
                      <Check className="h-4 w-4 text-primary" />
                    )}
                  </DropdownMenuItem>
                </Fragment>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Columns (list view only) */}
          {view === "list" && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button className={triggerCls}>
                  <Columns3 className="h-4 w-4 text-muted-foreground" />
                  Columns
                  <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="w-60">
                {SELECTABLE.map((c) => (
                  <DropdownMenuItem
                    key={c.id}
                    disabled={c.disabled}
                    onSelect={(e) => {
                      e.preventDefault();
                      if (!c.disabled) toggleColumn(c.id);
                    }}
                    className="flex items-center justify-between"
                  >
                    <span>
                      {c.label}
                      {c.hint && (
                        <span className="ml-1 text-xs text-muted-foreground">
                          ({c.hint})
                        </span>
                      )}
                    </span>
                    {!c.disabled && enabledCols.has(c.id) && (
                      <Check className="h-4 w-4 text-primary" />
                    )}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          )}

          {/* View toggle */}
          <div className="ml-auto flex items-center gap-0.5 rounded-md bg-muted p-0.5">
            {(["list", "card"] as ViewMode[]).map((mode) => {
              const Icon = mode === "list" ? LayoutList : LayoutGrid;
              return (
                <button
                  key={mode}
                  onClick={() => selectView(mode)}
                  title={mode === "list" ? "List view" : "Card view"}
                  aria-label={`${mode} view`}
                  className={cn(
                    "flex items-center justify-center rounded p-1.5 transition-colors",
                    view === mode
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  <Icon className="size-3.5" />
                </button>
              );
            })}
          </div>
        </FilterBar>

        {scanOpen && (
          <div className="border-b border-border bg-card px-4 py-3">
            <div className="max-w-2xl">
              <ScanBox
                onResolved={onScan}
                placeholder="Scan a product or batch label…"
                hint="Opens the product it names."
              />
            </div>
          </div>
        )}

        {/* Body */}
        {isError ? (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4" />
            Failed to load products.
          </div>
        ) : !isLoading && totalCount === 0 ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-2 py-20 text-center text-muted-foreground">
            <Package className="size-8" />
            No products found.
          </div>
        ) : view === "list" ? (
          <div className="flex-1 overflow-x-auto bg-card">
            <table className="min-w-full text-sm">
              <thead className="border-b border-border bg-muted/40">
                <tr>
                  {activeColumns.map((c) => {
                    const active = c.sortKey && sortField === c.sortKey;
                    const SortIcon = !active
                      ? ChevronsUpDown
                      : sortDesc
                        ? ChevronDown
                        : ChevronUp;
                    return (
                      <Th key={c.id} align={c.align ?? "left"}>
                        {c.sortKey ? (
                          <button
                            onClick={() => toggleSort(c.sortKey!)}
                            className={cn(
                              "group inline-flex items-center gap-1 hover:text-foreground",
                              c.align === "right" && "flex-row-reverse",
                              active && "text-foreground",
                            )}
                            title={`Sort by ${c.label}`}
                          >
                            {c.label}
                            <SortIcon
                              className={cn(
                                "size-3",
                                active
                                  ? "text-foreground"
                                  : "text-muted-foreground/40 group-hover:text-muted-foreground",
                              )}
                            />
                          </button>
                        ) : (
                          c.label
                        )}
                      </Th>
                    );
                  })}
                  {/* Grouped, the count sits here, as nothing else says it. A
                      flat list leaves it to the pager below, which already
                      reads "1–5 of 5" (Nii, 2026-10-22: the "5 of 5" here
                      should go). */}
                  <Th align="right" className="w-24">
                    {!isLoading && grouped ? `${totalCount} products` : ""}
                  </Th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {isLoading &&
                  Array.from({ length: 6 }).map((_, i) => (
                    <tr key={i}>
                      <td
                        colSpan={activeColumns.length + 1}
                        className="px-4 py-3"
                      >
                        <div className="h-5 animate-pulse rounded bg-muted" />
                      </td>
                    </tr>
                  ))}
                {!isLoading && !grouped && templates.map(renderListRow)}
                {!isLoading &&
                  grouped &&
                  groups.map((group) => (
                    <Fragment key={group.key}>
                      <tr className="bg-muted/40">
                        <td
                          colSpan={activeColumns.length + 1}
                          className="px-4 py-2"
                        >
                          {groupHeaderButton(group)}
                        </td>
                      </tr>
                      {expanded.has(group.key) && (
                        <GroupSection
                          key={`${group.key}-${sectionKey}`}
                          view="list"
                          params={baseParams}
                          groupBy={groupsParams.by}
                          groupKey={group.key}
                          count={group.count}
                          size={pageSize}
                          colSpan={activeColumns.length + 1}
                          render={renderListRow}
                        />
                      )}
                    </Fragment>
                  ))}
              </tbody>
            </table>
          </div>
        ) : (
          // Card view
          <div className="flex flex-col gap-5">
            {isLoading &&
              !grouped &&
              Array.from({ length: 8 }).map((_, i) => (
                <div key={i} className="h-32 animate-pulse rounded-xl bg-muted" />
              ))}
            {!isLoading && !grouped && (
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                {templates.map(renderCard)}
              </div>
            )}
            {!isLoading &&
              grouped &&
              groups.map((group) => (
                <div key={group.key} className="flex flex-col gap-3">
                  {groupHeaderButton(group)}
                  {expanded.has(group.key) && (
                    <GroupSection
                      key={`${group.key}-${sectionKey}`}
                      view="card"
                      params={baseParams}
                      groupBy={groupsParams.by}
                      groupKey={group.key}
                      count={group.count}
                      size={pageSize}
                      render={renderCard}
                    />
                  )}
                </div>
              ))}
          </div>
        )}

        {/* How many rows to pull, and where you are. Grouped, each open
            heading carries its own pager instead; the size chips still set
            how many it shows at a time. */}
        <div className="flex items-center gap-4 border-t border-border bg-card px-4 py-2.5">
          <PageSizeChips
            sizes={PAGE_SIZES}
            value={pageSize}
            onChange={(size) => {
              setPageSize(size);
              setPage(1);
            }}
          />
          {!grouped && !isLoading && (
            <Pager
              page={page}
              pages={totalPages}
              size={pageSize}
              total={totalCount}
              busy={listQuery.isFetching}
              onPage={setPage}
              noun="products"
            />
          )}
        </div>
      </div>
    </PermissionGate>
  );
}
