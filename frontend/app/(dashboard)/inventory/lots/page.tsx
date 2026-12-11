"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  AlertCircle,
  History,
  Loader2,
  Plus,
  ScanLine,
  Search,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { ProductCombobox } from "@/components/shared/ProductCombobox";
import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  createLot,
  deleteLot,
  fetchLotTraceability,
  fetchLots,
  fetchLotsSummary,
  getInventorySettings,
  updateInventorySettings,
  updateLot,
  type Lot,
  type LotTraceabilityRow,
  type ScanResult,
} from "@/lib/inventory";
import { ScanBox } from "@/components/shared/ScanBox";
import {
  Breadcrumbs,
  ErpInput,
  Field,
  FilterCheck,
  GhostButton,
  ListTable,
  Pager,
  PrimaryButton,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import {
  pageNumber,
  useDebouncedValue,
  useListState,
} from "@/lib/use-list-state";
import { SHOW_SCANNING } from "@/lib/inventory-ui-flags";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

/** Trim trailing zeros so 10.000000 reads as 10, but 2.5 stays 2.5. */
function formatQty(value: string): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  return String(Number(n.toFixed(6)));
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleDateString();
}

function formatWhen(value: string | null): string {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleString();
}

/** Just the urgency word, so it can sit beside either a date or a date input.
 *
 *  Split out because making the date editable must not cost the reader the
 *  signal — an editor needs to see "expired" as plainly as a viewer does. */
function ExpiryBadge({ lot }: { lot: Lot }) {
  if (!lot.expiration_date) return null;
  const days = lot.days_to_expiry;
  const soon = days !== null && days >= 0 && days <= 30;
  if (lot.expired) {
    return (
      <span className="text-xs font-medium text-destructive">expired</span>
    );
  }
  if (soon) {
    return (
      <span className="text-xs font-medium text-amber-600 dark:text-amber-400">
        {days}d
      </span>
    );
  }
  return null;
}

/** How close to expiry, in words. Null expiry is the common case and reads as
 *  a dash rather than "never" — most batches simply have no date on the box. */
function ExpiryCell({ lot }: { lot: Lot }) {
  if (!lot.expiration_date) {
    return <span className="text-muted-foreground">—</span>;
  }
  const days = lot.days_to_expiry;
  const soon = days !== null && days >= 0 && days <= 30;
  return (
    <span
      className={cn(
        "whitespace-nowrap",
        lot.expired
          ? "font-medium text-destructive"
          : soon
            ? "font-medium text-amber-600 dark:text-amber-400"
            : "text-muted-foreground",
      )}
    >
      {formatDate(lot.expiration_date)}
      <span className="ml-1.5">
        <ExpiryBadge lot={lot} />
      </span>
    </span>
  );
}

/** Mounted only while open, so its state starts fresh each time. */
function NewLotModal({
  onClose,
  onDone,
}: {
  onClose: () => void;
  onDone: () => void;
}) {
  const [product, setProduct] = useState<{ id: string; name: string } | null>(
    null,
  );
  const [name, setName] = useState("");
  const [expiry, setExpiry] = useState("");
  const [ref, setRef] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ready = product !== null && name.trim() !== "";

  async function submit() {
    if (!product) return;
    setSubmitting(true);
    setError(null);
    try {
      await createLot({
        productId: product.id,
        name: name.trim(),
        expirationDate: expiry || null,
        ref: ref.trim() || null,
      });
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save the lot.");
      setSubmitting(false);
    }
  }

  return (
    <Modal open onClose={onClose} title="New Batch or Serial" maxWidth="max-w-xl">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}

        <p className="text-[13px] text-muted-foreground">
          Batches are normally created by naming one while receiving. Use this
          when you need the record — and its expiry date — before the goods
          arrive.
        </p>

        {/* Two columns, matching the reference's Batch Details block. The
            product picker spans both because a combobox in half a modal is a
            scrolling letterbox. */}
        <div className="grid gap-x-8 gap-y-5 sm:grid-cols-2">
          <Field
            label="Product"
            required
            className="sm:col-span-2"
            help="Only products set to Track By Batches or Serials can have one."
          >
            {product ? (
              <div className="flex h-9 items-center justify-between rounded-md bg-muted/70 px-3 text-sm">
                <span className="font-medium">{product.name}</span>
                <button
                  type="button"
                  onClick={() => setProduct(null)}
                  className="text-[13px] text-muted-foreground underline-offset-2 hover:underline"
                >
                  Change
                </button>
              </div>
            ) : (
              <ProductCombobox
                variantsOnly
                placeholder="Search a tracked product…"
                onSelect={(result) => {
                  if (result.variant_id) {
                    setProduct({
                      id: result.variant_id,
                      name: result.display_name,
                    });
                  }
                }}
              />
            )}
          </Field>

          <Field label="Batch / Serial number" required htmlFor="lot-name">
            <ErpInput
              id="lot-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="A-100"
            />
          </Field>

          <Field label="Expires" htmlFor="lot-expiry">
            <ErpInput
              id="lot-expiry"
              type="date"
              value={expiry}
              onChange={(e) => setExpiry(e.target.value)}
            />
          </Field>

          <Field label="Supplier ref" htmlFor="lot-ref">
            <ErpInput
              id="lot-ref"
              value={ref}
              onChange={(e) => setRef(e.target.value)}
            />
          </Field>
        </div>

        <div className="flex justify-end gap-2 border-t border-border pt-4">
          <GhostButton onClick={onClose} disabled={submitting}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={!ready || submitting}>
            {submitting && <Loader2 className="size-3.5 animate-spin" />}
            Save
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

/** Everywhere this batch has been, oldest first — the answer to "who got it?". */
function TraceabilityModal({
  lot,
  onClose,
}: {
  lot: Lot;
  onClose: () => void;
}) {
  const [rows, setRows] = useState<LotTraceabilityRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchLotTraceability(lot.id)
      .then((data) => {
        if (!cancelled) setRows(data);
      })
      .catch((err: unknown) => {
        if (!cancelled)
          setError(
            err instanceof Error ? err.message : "Failed to load the history.",
          );
      });
    return () => {
      cancelled = true;
    };
  }, [lot.id]);

  return (
    <Modal open onClose={onClose} title={`Where ${lot.name} has been`}>
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">
          {lot.product_name} · {formatQty(lot.on_hand)} on hand
        </p>

        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}

        {rows === null && !error ? (
          <div className="flex items-center justify-center py-8 text-sm text-muted-foreground">
            <Loader2 className="mr-2 size-4 animate-spin" />
            Loading…
          </div>
        ) : rows && rows.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">
            This batch has not moved yet.
          </p>
        ) : (
          <div className="max-h-[24rem] overflow-auto rounded-lg border border-border">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-muted/90 backdrop-blur">
                <tr className="text-left text-xs text-muted-foreground">
                  <th className="px-3 py-2 font-medium">When</th>
                  <th className="px-3 py-2 font-medium">Reference</th>
                  <th className="px-3 py-2 font-medium">Who</th>
                  <th className="px-3 py-2 font-medium text-right">Qty</th>
                  <th className="px-3 py-2 font-medium">Route</th>
                </tr>
              </thead>
              <tbody>
                {(rows ?? []).map((row) => (
                  <Tr key={row.id}>
                    <Td className="py-2 whitespace-nowrap text-muted-foreground tabular-nums">
                      {formatWhen(row.date)}
                    </Td>
                    <Td className="py-2 whitespace-nowrap font-medium">
                      {row.reference ?? "—"}
                    </Td>
                    <Td className="py-2 text-muted-foreground">
                      {/* The partner is the answer to "which customer got
                          this?"; the user is who moved it. */}
                      {row.partner_name ?? "—"}
                      {row.user_name && (
                        <span className="block text-xs">by {row.user_name}</span>
                      )}
                    </Td>
                    <Td align="right" className="py-2 tabular-nums">
                      {formatQty(row.quantity)}
                    </Td>
                    <Td className="py-2 text-xs text-muted-foreground">
                      {row.location_name ?? "—"} → {row.location_dest_name ?? "—"}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Modal>
  );
}

/** Batches per page. The register is read soonest-to-expire first, so the
 *  first page is the one that matters most mornings. */
const LOT_PAGE_SIZE = 50;

const LIST_DEFAULTS = { page: "1", q: "", stock: "", expiring: "" };

export default function LotsPage() {
  const perms = useAppPermissions("inventory");
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  /* Page, search and the two filters, mirrored into the URL. `?q=` is how the
     global scanner lands on one batch (NAP-190), and `?expiring=1` how the
     overview card lands on the batches it just named (NAP-208). */
  const [list, setList] = useListState(LIST_DEFAULTS);
  const page = pageNumber(list.page);
  const search = list.q;
  const inStockOnly = list.stock !== "";
  const expiringOnly = list.expiring !== "";
  const debouncedSearch = useDebouncedValue(search.trim(), 300);
  const narrow = (patch: Partial<typeof LIST_DEFAULTS>) =>
    setList({ ...patch, page: "1" });
  const setSearch = useCallback(
    (q: string) => setList({ q, page: "1" }),
    [setList],
  );
  const setInStockOnly = (on: boolean) => narrow({ stock: on ? "1" : "" });
  const setExpiringOnly = (on: boolean) => narrow({ expiring: on ? "1" : "" });
  const [tracing, setTracing] = useState<Lot | null>(null);
  const [scanOpen, setScanOpen] = useState(false);

  /** A scan filters this list; it never creates a batch (NAP-190).
   *
   *  Scanning an unknown label already fails at the resolve endpoint, so a
   *  code that gets here names something real. Creating one silently from a
   *  mis-scan is exactly how a warehouse ends up with two batches that differ
   *  by a transposed digit.
   */
  const onScan = useCallback(async (result: ScanResult): Promise<string> => {
    if (result.kind === "lot") {
      setSearch(result.label);
      return `batch ${result.label}`;
    }
    if (result.kind === "product") {
      // Its batches, not the product — this is the batch register.
      setSearch(result.product_name ?? result.label);
      return `batches of ${result.product_name ?? result.label}`;
    }
    throw new Error("Scan a batch label or a product, not a shelf.");
  }, [setSearch]);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);

  /* The company-wide expiry warning window (NAP-208), edited here rather than
     three clicks deep in Configuration.

     This is the screen where somebody asks "why am I being warned about this
     one and not that one", so it is the screen where the answer should be
     changeable. A setting filed under Warehouse Management is a setting nobody
     finds, and one nobody finds is one that stays at whatever it shipped as.

     Held as a string because blank is a real answer — "nobody has decided",
     which falls back to the built-in 30 days — and every numeric sentinel for
     empty is also a legal number of days. */
  const [horizon, setHorizon] = useState("");
  const [horizonSaved, setHorizonSaved] = useState("");
  const [savingHorizon, setSavingHorizon] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const settings = await getInventorySettings();
        if (cancelled) return;
        const current = settings.expiry_horizon_days?.toString() ?? "";
        setHorizon(current);
        setHorizonSaved(current);
      } catch {
        // Not fatal. The register is about batches; failing to read one
        // setting must not stop them being listed.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  /* One page of the register and its header counts, both asked of the server.
   *
   *  The screen used to walk every page of batches at a hundred a time and
   *  hold them all, re-walking the lot on every keystroke. The filters were
   *  already the server's; now the page is too, and `keepPreviousData` keeps
   *  the batches on screen while the next page or search is on its way. */
  const filter = {
    q: debouncedSearch || undefined,
    inStockOnly: inStockOnly || undefined,
    // A flag, not a window: the server measures each batch against its own
    // product category's horizon, so this list, the overview card and the
    // digest email always show the same set.
    expiringOnly: expiringOnly || undefined,
  };
  const pageParams = { ...filter, page, size: LOT_PAGE_SIZE };
  const lotsQuery = useQuery({
    queryKey: queryKeys.inventory.lots(pageParams),
    queryFn: () => fetchLots(pageParams),
    placeholderData: keepPreviousData,
  });
  const summaryQuery = useQuery({
    queryKey: queryKeys.inventory.lotsSummary(filter),
    queryFn: () => fetchLotsSummary(filter),
    placeholderData: keepPreviousData,
  });
  const rows: Lot[] = lotsQuery.data?.items ?? [];
  const loading = lotsQuery.isPending;
  const pages = lotsQuery.data?.pages ?? 1;
  const loadError = lotsQuery.error
    ? lotsQuery.error instanceof Error
      ? lotsQuery.error.message
      : "Failed to load lots."
    : null;

  // A narrower filter can leave fewer pages than the one we are on.
  useEffect(() => {
    if (lotsQuery.data && !lotsQuery.isPlaceholderData && page > Math.max(pages, 1)) {
      setList({ page: String(Math.max(pages, 1)) });
    }
  }, [lotsQuery.data, lotsQuery.isPlaceholderData, page, pages, setList]);

  // Page three opens at its first row, not where page two was left.
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    body.current?.scrollTo?.({ top: 0 });
  }, [page]);

  /** Every lot query — pages and the header — after anything that changes a
   *  batch: its date can move it into or out of "nearing expiry". */
  const refresh = useCallback(
    () => queryClient.invalidateQueries({ queryKey: ["inventory", "lots"] }),
    [queryClient],
  );

  /** Saved on blur, not per keystroke: a field that fires a PUT on every digit
   *  sends four requests to set 3650, and the last one to land wins rather
   *  than the last one typed. */
  async function saveHorizon() {
    const trimmed = horizon.trim();
    if (trimmed === horizonSaved) return;
    if (trimmed !== "") {
      const days = Number(trimmed);
      if (!Number.isInteger(days) || days < 0 || days > 3650) {
        setError("Expiry warning must be a whole number of days, 0 to 3650.");
        setHorizon(horizonSaved);
        return;
      }
    }
    setSavingHorizon(true);
    setError(null);
    try {
      // Explicit null clears it back to the built-in default, which is a
      // different request from not sending the field.
      const updated = await updateInventorySettings({
        expiry_horizon_days: trimmed === "" ? null : Number(trimmed),
      });
      const next = updated.expiry_horizon_days?.toString() ?? "";
      setHorizon(next);
      setHorizonSaved(next);
      // The list in front of you was filtered with the old window.
      if (expiringOnly) void refresh();
    } catch (err) {
      setHorizon(horizonSaved);
      setError(err instanceof Error ? err.message : "Failed to save the setting.");
    } finally {
      setSavingHorizon(false);
    }
  }

  /** Expiry is the one field worth editing in place — a batch often arrives
   *  before anyone reads the date off the box. */
  async function saveExpiry(lot: Lot, value: string) {
    const next = value || null;
    if (next === lot.expiration_date) return;
    setBusy(true);
    setError(null);
    try {
      await updateLot(lot.id, { expirationDate: next });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save the date.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(lot: Lot) {
    setBusy(true);
    setError(null);
    try {
      await deleteLot(lot.id);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete.");
    } finally {
      setBusy(false);
    }
  }

  // Every batch the filter matches, not only this page.
  const expiredCount = summaryQuery.data?.expired ?? 0;

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB]} current="Batches & Serials" />
        {!loading && expiredCount > 0 && (
          <span className="flex items-center gap-1.5 text-xs font-medium text-destructive">
            <TriangleAlert className="size-3.5" />
            {expiredCount} expired
          </span>
        )}
      </div>

      <div ref={body} className="flex-1 overflow-auto">
        {(error ?? loadError) && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error ?? loadError}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 border-b border-border bg-card px-4 py-2.5">
          <div className="relative max-w-xs w-full">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search batch, reference or product…"
              className="h-8 rounded-md border-transparent bg-muted/70 pl-8 text-sm focus:bg-card"
            />
          </div>
          {/* Scanning a batch label filters to it — the common case is standing
              in front of a box asking "what is this and where has it been"
              (NAP-190). Off until there is hardware to do it with. */}
          {SHOW_SCANNING && (
            <Button
              variant={scanOpen ? "default" : "outline"}
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={() => setScanOpen((open) => !open)}
              aria-pressed={scanOpen}
            >
              <ScanLine className="size-3.5" />
              Scan
            </Button>
          )}
          <FilterCheck
            label="In stock only"
            checked={inStockOnly}
            onChange={setInStockOnly}
          />
          <FilterCheck
            label="Nearing expiry"
            checked={expiringOnly}
            onChange={setExpiringOnly}
          />
          {/* The window that filter uses, right beside it. "Why is this one
              flagged and not that one" is asked here, so it is answerable and
              changeable here. */}
          {perms.has("configure") && (
            <label className="flex h-8 shrink-0 items-center gap-1.5 text-[13px] text-muted-foreground">
              warn
              <Input
                type="number"
                min={0}
                max={3650}
                value={horizon}
                onChange={(e) => setHorizon(e.target.value)}
                onBlur={() => void saveHorizon()}
                placeholder="30"
                disabled={savingHorizon}
                aria-label="Expiry warning, days ahead"
                className="h-8 w-16 rounded-md border-transparent bg-muted/70 text-sm focus:bg-card"
              />
              days ahead
            </label>
          )}
          {perms.has("configure") && (
            <Button
              size="sm"
              className="h-8 text-xs shrink-0 ml-auto"
              onClick={() => setCreating(true)}
            >
              <Plus className="mr-1.5 size-3.5" />
              New Batch
            </Button>
          )}
        </div>

        {SHOW_SCANNING && scanOpen && (
          <div className="mb-4 max-w-2xl">
            <ScanBox
              onResolved={onScan}
              placeholder="Scan a batch label…"
              hint="Filters the register. Scanning never creates a batch."
            />
          </div>
        )}

        <div
          className={cn(
            "overflow-x-auto border-t border-border transition-opacity",
            lotsQuery.isPlaceholderData && "opacity-60",
          )}
        >
          {loading ? (
            <div className="flex items-center justify-center py-16 text-sm text-muted-foreground">
              <Loader2 className="mr-2 size-4 animate-spin" />
              Loading…
            </div>
          ) : rows.length === 0 ? (
            <div className="px-4 py-16 text-center text-sm text-muted-foreground">
              {search || inStockOnly || expiringOnly
                ? "No batches match this filter."
                : "No batches or serials yet. They are created when you name one while receiving a tracked product."}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <ListTable
                minWidth="min-w-[760px]"
                head={
                  <>
                    <Th>Batch / Serial</Th>
                    <Th>Product</Th>
                    <Th>Type</Th>
                    <Th align="right">On hand</Th>
                    <Th>Expires</Th>
                    <Th />
                  </>
                }
              >
                  {rows.map((lot) => (
                    <Tr key={lot.id}>
                      <Td className="font-medium">
                        {lot.name}
                        {lot.ref && (
                          <span className="ml-2 text-xs text-muted-foreground">
                            {lot.ref}
                          </span>
                        )}
                      </Td>
                      <Td className="text-muted-foreground">
                        {lot.product_name}
                      </Td>
                      <Td>
                        <span className="rounded-md bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                          {lot.tracking === "serial" ? "Serial" : "Lot"}
                        </span>
                      </Td>
                      <Td align="right" className="tabular-nums">
                        {formatQty(lot.on_hand)}
                        {/* The same quantity in the packs it arrived in
                            (NAP-211). Units stay the number on top, because
                            that is what every other figure in the module is
                            in; the packs are the sentence somebody says out
                            loud. Absent on a batch with no packaging, and
                            below one full pack, where "0 Box + 300 units"
                            would say less than the number already did. */}
                        {lot.on_hand_packs && (
                          <span className="block text-[11px] font-normal text-muted-foreground">
                            {lot.on_hand_packs}
                          </span>
                        )}
                      </Td>
                      <Td>
                        {perms.has("configure") ? (
                          <div className="flex items-center gap-2">
                            <Input
                              aria-label={`Expiry date for ${lot.name}`}
                              type="date"
                              key={`${lot.id}-${lot.expiration_date ?? ""}`}
                              defaultValue={lot.expiration_date ?? ""}
                              onBlur={(e) =>
                                void saveExpiry(lot, e.target.value)
                              }
                              disabled={busy}
                              className={cn(
                                "h-7 w-40 text-xs",
                                lot.expired && "border-destructive/50",
                              )}
                            />
                            <ExpiryBadge lot={lot} />
                          </div>
                        ) : (
                          <ExpiryCell lot={lot} />
                        )}
                      </Td>
                      <Td align="right">
                        <div className="flex items-center justify-end gap-3">
                          <button
                            onClick={() => setTracing(lot)}
                            className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
                          >
                            <History className="size-3.5" />
                            History
                          </button>
                          {perms.canDelete && (
                            <button
                              aria-label={`Delete ${lot.name}`}
                              onClick={() => void remove(lot)}
                              disabled={busy}
                              className="text-muted-foreground hover:text-destructive disabled:opacity-50"
                            >
                              <Trash2 className="size-3.5" />
                            </button>
                          )}
                        </div>
                      </Td>
                    </Tr>
                  ))}
                </ListTable>
            </div>
          )}
        </div>
      </div>
      {!loading && (
        <div className="flex shrink-0 items-center border-t border-border bg-card px-4 py-2.5">
          <Pager
            page={page}
            pages={pages}
            size={LOT_PAGE_SIZE}
            total={lotsQuery.data?.total ?? 0}
            busy={lotsQuery.isFetching}
            onPage={(next) => setList({ page: String(next) })}
            noun="batches"
          />
        </div>
      )}

      {creating && (
        <NewLotModal
          onClose={() => setCreating(false)}
          onDone={() => {
            setCreating(false);
            void refresh();
          }}
        />
      )}
      {tracing && (
        <TraceabilityModal lot={tracing} onClose={() => setTracing(null)} />
      )}
    </div>
  );
}
