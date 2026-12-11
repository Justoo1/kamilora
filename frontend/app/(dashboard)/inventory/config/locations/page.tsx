"use client";

import { useState, useEffect, useMemo, useRef } from "react";
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  Search,
  Plus,
  Pencil,
  Trash2,
  AlertCircle,
  Loader2,
  MapPin,
  Lock,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Breadcrumbs,
  ListTable,
  Pager,
  PrimaryButton,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import {
  pageNumber,
  useDebouncedValue,
  useListState,
} from "@/lib/use-list-state";
import {
  fetchStockLocationPage,
  fetchStockLocations,
  fetchWarehouses,
  createStockLocation,
  updateStockLocation,
  deleteStockLocation,
  isStorageLocation,
  type StockLocation,
  type StockWarehouse,
} from "@/lib/inventory";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

const inputClass =
  "w-full rounded-lg border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary";

const pathOf = (row: StockLocation) => row.complete_name ?? row.name;

function LocationModal({
  open,
  onClose,
  initial,
  allRows,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  initial?: StockLocation | null;
  allRows: StockLocation[];
  onSaved: (loc: StockLocation) => void;
}) {
  const [name, setName] = useState("");
  const [parentId, setParentId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setParentId(initial?.location_id ?? "");
      setError(null);
    }
  }, [open, initial]);

  // A location can't parent onto itself. Descendants are rejected server-side
  // (409) — the tree here is shallow enough that filtering only self keeps the
  // picker simple without hiding legitimate targets.
  const parentOptions = useMemo(
    () => allRows.filter((r) => r.id !== initial?.id),
    [allRows, initial],
  );

  async function handleSubmit() {
    if (!name.trim()) {
      setError("Name is required.");
      return;
    }
    setSubmitting(true);
    setError(null);
    // No type: every location made here is internal, and an edit keeps the
    // type a location already has (the server ignores it on update).
    const payload = {
      name: name.trim(),
      location_id: parentId || null,
    };
    try {
      const saved = initial
        ? await updateStockLocation(initial.id, payload)
        : await createStockLocation(payload);
      onSaved(saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save shelf.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={initial ? "Edit Shelf" : "New Shelf"}
    >
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <div className="space-y-1.5">
          <label
            htmlFor="loc-name"
            className="text-xs font-medium text-muted-foreground"
          >
            Name <span className="text-destructive">*</span>
          </label>
          <Input
            id="loc-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Shelf 4"
            disabled={submitting}
            autoFocus
          />
        </div>
        <div className="space-y-1.5">
          <label
            htmlFor="loc-parent"
            className="text-xs font-medium text-muted-foreground"
          >
            Parent Shelf
          </label>
          <select
            id="loc-parent"
            value={parentId}
            onChange={(e) => setParentId(e.target.value)}
            disabled={submitting}
            className={inputClass}
          >
            <option value="">— None (top level) —</option>
            {parentOptions.map((r) => (
              <option key={r.id} value={r.id}>
                {pathOf(r)}
              </option>
            ))}
          </select>
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <Button
            variant="outline"
            size="sm"
            onClick={onClose}
            disabled={submitting}
          >
            Cancel
          </Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {initial ? "Save Changes" : "Create Shelf"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function DeleteModal({
  open,
  onClose,
  item,
  onDeleted,
}: {
  open: boolean;
  onClose: () => void;
  item: StockLocation | null;
  onDeleted: (id: string) => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (open) setError(null);
  }, [open]);

  async function handleDelete() {
    if (!item) return;
    setDeleting(true);
    try {
      await deleteStockLocation(item.id);
      onDeleted(item.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete shelf.");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Delete Shelf">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <p className="text-sm text-muted-foreground">
          Delete{" "}
          <span className="font-semibold text-foreground">
            {item ? pathOf(item) : ""}
          </span>
          ? A shelf with shelves inside it or stock on it cannot be deleted.
          This cannot be undone.
        </p>
        <div className="flex justify-end gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={onClose}
            disabled={deleting}
          >
            Cancel
          </Button>
          <Button
            size="sm"
            className="bg-destructive hover:bg-destructive/90"
            onClick={handleDelete}
            disabled={deleting}
          >
            {deleting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            Delete Shelf
          </Button>
        </div>
      </div>
    </Modal>
  );
}

const LOCATION_PAGE_SIZE = 50;

const LIST_DEFAULTS = { page: "1", q: "" };

export default function InventoryLocationsPage() {
  const perms = useAppPermissions("inventory");
  const queryClient = useQueryClient();
  const [list, setList] = useListState(LIST_DEFAULTS);
  const page = pageNumber(list.page);
  const search = list.q;
  const setSearch = (q: string) => setList({ q, page: "1" });
  const debouncedSearch = useDebouncedValue(search.trim(), 300);
  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<StockLocation | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<StockLocation | null>(null);

  /* The table is a page of storage locations, searched and paged by the
     server. The whole tree is still fetched once, separately: the Parent
     Location picker has to offer every node, including the structural ones the
     table leaves out. */
  const tableParams = {
    page,
    size: LOCATION_PAGE_SIZE,
    q: debouncedSearch || undefined,
    storageOnly: true,
  };
  const tableQuery = useQuery({
    queryKey: queryKeys.inventory.locationPage(tableParams),
    queryFn: () => fetchStockLocationPage(tableParams),
    placeholderData: keepPreviousData,
  });
  const treeQuery = useQuery({
    queryKey: queryKeys.inventory.locations({}),
    queryFn: () => fetchStockLocations(),
  });
  const warehousesQuery = useQuery({
    queryKey: queryKeys.inventory.warehouses(),
    queryFn: () => fetchWarehouses(),
  });
  const rows: StockLocation[] = useMemo(() => treeQuery.data ?? [], [treeQuery.data]);
  const warehouses: StockWarehouse[] = useMemo(
    () => warehousesQuery.data ?? [],
    [warehousesQuery.data],
  );
  const filtered: StockLocation[] = tableQuery.data?.items ?? [];
  const loading = tableQuery.isPending;
  const pages = tableQuery.data?.pages ?? 1;
  const loadError = tableQuery.error ?? treeQuery.error ?? warehousesQuery.error;
  const error = loadError
    ? loadError instanceof Error
      ? loadError.message
      : "Failed to load shelves."
    : null;

  // A narrower search can leave fewer pages than the one we are on.
  useEffect(() => {
    if (tableQuery.data && !tableQuery.isPlaceholderData && page > Math.max(pages, 1)) {
      setList({ page: String(Math.max(pages, 1)) });
    }
  }, [tableQuery.data, tableQuery.isPlaceholderData, page, pages, setList]);

  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    body.current?.scrollTo?.({ top: 0 });
  }, [page]);

  /** Which location each warehouse keeps its stock in, so the row that is a
   *  warehouse's default can say so. A tenant with several warehouses has
   *  several defaults, hence a map rather than one id. */
  const defaultStockOf = useMemo(() => {
    const byLocation = new Map<string, StockWarehouse>();
    for (const wh of warehouses) {
      if (wh.lot_stock_id) byLocation.set(wh.lot_stock_id, wh);
    }
    return byLocation;
  }, [warehouses]);

  /** How many structural rows the table leaves out, from the whole tree. */
  const hiddenCount = useMemo(
    () => rows.filter((r) => !isStorageLocation(r)).length,
    [rows],
  );

  // A rename or reparent reflows descendant paths server-side, so every
  // location query — the page and the tree — is re-asked rather than patched.
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: ["inventory", "locations"] });

  function handleSaved() {
    void refresh();
    setShowCreate(false);
    setEditTarget(null);
  }

  function handleDeleted() {
    void refresh();
    setDeleteTarget(null);
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB]} current="Shelves" />
        {perms.has("configure") && (
          <PrimaryButton onClick={() => setShowCreate(true)}>
            <Plus className="size-3.5" />
            New Shelf
          </PrimaryButton>
        )}
      </div>

      <div ref={body} className="flex-1 overflow-auto">
        {error && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-card px-4 py-2.5">
          <div className="relative max-w-xs w-full">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search shelves…"
              className="h-8 rounded-md border-transparent bg-muted/70 pl-8 text-sm focus:bg-card"
            />
          </div>
          {hiddenCount > 0 && (
            <p
              className="text-xs text-muted-foreground shrink-0"
              title="Vendors, Customers, Inventory adjustment and the warehouse root group the tree together — they're selectable as a parent, but nothing is stocked in them."
            >
              {hiddenCount} structural hidden
            </p>
          )}
        </div>

        <div
          className={cn(
            "overflow-x-auto border-t border-border transition-opacity",
            tableQuery.isPlaceholderData && "opacity-60",
          )}
        >
          <ListTable
            head={
              <>
                <Th>Shelf</Th>
                <Th />
              </>
            }
          >
              {loading ? (
                <tr>
                  <td
                    colSpan={2}
                    className="px-4 py-10 text-center text-muted-foreground"
                  >
                    <Loader2 className="size-5 animate-spin inline" />
                  </td>
                </tr>
              ) : (
                filtered.map((row) => (
                  <Tr key={row.id}>
                    <Td className="py-3">
                      <div className="flex items-center gap-2.5">
                        <div className="flex items-center justify-center size-7 rounded-lg bg-muted shrink-0">
                          <MapPin className="size-3.5 text-muted-foreground" />
                        </div>
                        <span className="font-medium text-foreground">
                          {pathOf(row)}
                        </span>
                        {defaultStockOf.has(row.id) && (
                          <span
                            className="inline-flex items-center rounded-md bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary"
                            title={`Where ${defaultStockOf.get(row.id)?.name} stores stock by default — receipts land here and deliveries ship from here.`}
                          >
                            Default stock
                          </span>
                        )}
                        {row.is_seed && (
                          <span
                            className="inline-flex items-center gap-1 rounded-md bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                            title="Part of the warehouse skeleton — can be renamed, but not deleted."
                          >
                            <Lock className="size-2.5" />
                            Built in
                          </span>
                        )}
                      </div>
                    </Td>
                    <Td className="py-3">
                      <div className="flex items-center justify-end gap-1.5">
                        {perms.has("configure") && (
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 w-7 p-0"
                            onClick={() => setEditTarget(row)}
                            title="Edit"
                          >
                            <Pencil className="size-3.5" />
                          </Button>
                        )}
                        {perms.canDelete && !row.is_seed && (
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 w-7 p-0 hover:text-destructive hover:bg-destructive/5"
                            onClick={() => setDeleteTarget(row)}
                            title="Delete"
                          >
                            <Trash2 className="size-3.5" />
                          </Button>
                        )}
                      </div>
                    </Td>
                  </Tr>
                ))
              )}
            </ListTable>
          {!loading && filtered.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
              <MapPin className="size-10 text-primary/20" />
              <p className="text-sm font-medium text-foreground">
                {search ? `No results for "${search}"` : "No shelves yet."}
              </p>
            </div>
          )}
        </div>
      </div>
      {!loading && (
        <div className="flex shrink-0 items-center border-t border-border bg-card px-4 py-2.5">
          <Pager
            page={page}
            pages={pages}
            size={LOCATION_PAGE_SIZE}
            total={tableQuery.data?.total ?? 0}
            busy={tableQuery.isFetching}
            onPage={(next) => setList({ page: String(next) })}
            noun="shelves"
          />
        </div>
      )}


      <LocationModal
        open={showCreate || editTarget !== null}
        onClose={() => {
          setShowCreate(false);
          setEditTarget(null);
        }}
        initial={editTarget}
        allRows={rows}
        onSaved={handleSaved}
      />
      <DeleteModal
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        item={deleteTarget}
        onDeleted={handleDeleted}
      />
    </div>
  );
}
