"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Plus,
  AlertCircle,
  ClipboardPlus,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CalendarDays,
  Loader2,
  Printer,
  Search,
  Trash2,
  X,
} from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SortHeader } from "@/components/shared/SortHeader";
import { useSettings } from "@/context/settings-context";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  bulkDeleteReservations,
  fetchCalendarPrintPdf,
  fetchCheckinDetailPdf,
  fetchCheckoutDetailPdf,
  getReservations,
  RESERVATION_PAGER_SCOPE,
  RESERVATION_STATE_LABELS,
  type ReservationListItem,
  type ReservationState,
} from "@/lib/facility";
import { todayIsoInZone } from "@/lib/format";
import { ariaSort, nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { rememberRecordList } from "@/lib/record-pager";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { QuickReservationModal } from "./QuickReservationModal";

const PAGE_SIZE = 24;

// Search, filters, sort and page live in the URL (CB-16), so a filtered,
// sorted view is a shareable link.
const FILTER_DEFAULTS = {
  q: "",
  state: "",
  date_from: "",
  date_to: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const TH = "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

const STATE_TABS: { label: string; value: ReservationState | "" }[] = [
  { label: "All", value: "" },
  { label: "Draft", value: "draft" },
  { label: "Tentative", value: "tentative" },
  { label: "Confirmed", value: "confirm" },
  { label: "Done", value: "done" },
  { label: "Cancelled", value: "cancel" },
];

const STATE_CLASSES: Record<ReservationState, string> = {
  draft: "bg-muted text-muted-foreground",
  tentative: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  confirm: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  done: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  cancel: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
};

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="size-3.5 rounded bg-muted" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-32" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-16" /></td>
      <td className="px-4 py-3" />
    </tr>
  );
}

export function ReservationListContent() {
  const router = useRouter();
  const qc = useQueryClient();
  const { formatDate, settings } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const page = filters.page;
  const stateFilter = filters.state as ReservationState | "";
  const dateFrom = filters.date_from;
  const dateTo = filters.date_to;
  const sortState = { sort: filters.sort, dir: filters.dir };
  const [search, setSearch] = useState(filters.q);
  const debouncedSearch = useDebouncedValue(search.trim());
  // Typing updates the box at once; the URL (and the request) follows the
  // debounced value.
  useEffect(() => {
    if (debouncedSearch !== filters.q) {
      setFilters({ q: debouncedSearch, page: 1 });
      setSelectedIds(new Set());
    }
  }, [debouncedSearch, filters.q, setFilters]);
  const [quickReserveOpen, setQuickReserveOpen] = useState(false);
  // Selection is page-scoped, not dataset-wide — cleared whenever the page
  // or a filter changes rather than tracked across the full result set.
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [deleteTargets, setDeleteTargets] = useState<ReservationListItem[] | null>(null);
  const [printError, setPrintError] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);

  // The list's query minus page/size — also what the record pager re-runs.
  const listQuery = {
    state: stateFilter || undefined,
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
    q: filters.q || undefined,
    sort: sortParam(filters.sort, filters.dir),
  };

  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.facility.reservations.list({
      page,
      state: stateFilter || null,
      dateFrom,
      dateTo,
      q: filters.q,
      sort: sortParam(filters.sort, filters.dir) ?? null,
    }),
    queryFn: () => getReservations({ ...listQuery, page, size: PAGE_SIZE }),
  });

  const items = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;

  // Saves this page and its query, so the reservation page's ‹ › step through
  // the list in this order, loading further pages as needed.
  function openReservation(reservationId: string) {
    rememberRecordList(
      RESERVATION_PAGER_SCOPE,
      { total: totalItems, pageSize: PAGE_SIZE, pages: { [data?.page ?? page]: items.map((r) => r.id) }, query: listQuery },
      reservationId,
    );
    router.push(`/facility/reservations/${reservationId}`);
  }

  function changePage(next: number) {
    setFilters({ page: next });
    setSelectedIds(new Set());
  }

  function changeFilter(patch: Partial<typeof FILTER_DEFAULTS>) {
    setFilters({ ...patch, page: 1 });
    setSelectedIds(new Set());
  }

  function onSort(field: string) {
    changeFilter(nextSort(sortState, field));
  }

  function toggleSelected(id: string) {
    setSelectedIds((ids) => {
      const next = new Set(ids);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const allOnPageSelected = items.length > 0 && items.every((r) => selectedIds.has(r.id));

  function toggleSelectAll() {
    setSelectedIds((ids) => {
      if (allOnPageSelected) return new Set();
      const next = new Set(ids);
      items.forEach((r) => next.add(r.id));
      return next;
    });
  }

  const {
    mutate: runBulkDelete,
    isPending: deleting,
    data: deleteResult,
    error: deleteError,
    reset: resetDeleteResult,
  } = useMutation({
    mutationFn: (ids: string[]) => bulkDeleteReservations(ids),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: queryKeys.facility.reservations.all() });
      setSelectedIds(new Set());
      if (result.failed.length === 0) setDeleteTargets(null);
    },
  });

  // Falls back to today when no range is set in the filter bar, so the
  // action is always usable even before a coordinator has picked dates.
  const today = () => todayIsoInZone(settings.timezone);
  const printRange = { date_from: dateFrom || today(), date_to: dateTo || today() };

  // Opens the tab synchronously (before the await) so popup blockers don't
  // eat it — same idiom as the products module's label/barcode printing.
  async function openPdf(fetcher: () => Promise<Blob>) {
    if (printing) return;
    setPrintError(null);
    setPrinting(true);
    const win = window.open("", "_blank");
    try {
      const blob = await fetcher();
      const url = URL.createObjectURL(blob);
      if (win) win.location.href = url;
      else window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      win?.close();
      setPrintError(err instanceof ApiError ? err.message : "Could not generate the PDF.");
    } finally {
      setPrinting(false);
    }
  }

  function openDeleteModal(targets: ReservationListItem[]) {
    resetDeleteResult();
    setDeleteTargets(targets);
  }

  function handleDeleteConfirm() {
    if (!deleteTargets) return;
    runBulkDelete(deleteTargets.map((r) => r.id));
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Reservations</h1>
        </div>
        <div className="flex items-center gap-2">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                disabled={printing}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {printing ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
                Print
                <ChevronDown className="size-3 text-muted-foreground" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuItem onSelect={() => void openPdf(() => fetchCheckinDetailPdf(printRange))}>
                Check-In Sheet
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => void openPdf(() => fetchCheckoutDetailPdf(printRange))}>
                Check-Out Sheet
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => void openPdf(() => fetchCalendarPrintPdf(printRange))}>
                Schedule
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <PermissionGate appId="facility" action="create">
            <button
              onClick={() => setQuickReserveOpen(true)}
              className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              <CalendarDays className="size-3.5" />
              Quick Reserve
            </button>
            <button
              onClick={() => router.push("/facility/reservations/new")}
              title="A reservation filled in by hand, for bookings that aren't planned from a study"
              className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              <Plus className="size-3.5" />
              New Reservation
            </button>
          </PermissionGate>
          <PermissionGate appId="facility" action="plan">
            <button
              onClick={() => router.push("/facility/planning/new")}
              title="Plan a study from its design; the reservation is made for it"
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              <ClipboardPlus className="size-3.5" />
              New Planning
            </button>
          </PermissionGate>
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="relative w-full sm:w-72 shrink-0">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search reservation, study, sponsor, room, staff…"
            aria-label="Search reservations"
            className="h-8 w-full rounded-lg border border-border bg-card pl-8 pr-8 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
          {search && (
            <button
              type="button"
              onClick={() => {
                setSearch("");
                changeFilter({ q: "" });
              }}
              aria-label="Clear search"
              className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
            >
              <X className="size-3.5" />
            </button>
          )}
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
          {STATE_TABS.map((tab) => (
            <button
              key={tab.value}
              onClick={() => changeFilter({ state: tab.value })}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                stateFilter === tab.value
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => changeFilter({ date_from: e.target.value })}
            aria-label="From date"
            className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
          <span className="text-xs text-muted-foreground">–</span>
          <input
            type="date"
            value={dateTo}
            onChange={(e) => changeFilter({ date_to: e.target.value })}
            aria-label="To date"
            className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
      </div>

      {selectedIds.size > 0 && (
        <div className="flex items-center justify-between px-4 py-2 border-b border-border bg-muted/30">
          <span className="text-xs font-medium text-foreground">
            {selectedIds.size} selected
          </span>
          <div className="flex items-center gap-3">
            <button
              onClick={() => setSelectedIds(new Set())}
              className="text-xs font-medium text-muted-foreground hover:text-foreground transition-colors"
            >
              Clear
            </button>
            <PermissionGate appId="facility" action="delete">
              <button
                onClick={() =>
                  openDeleteModal(items.filter((r) => selectedIds.has(r.id)))
                }
                className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
              >
                <Trash2 className="size-3.5" />
                Delete Selected
              </button>
            </PermissionGate>
          </div>
        </div>
      )}

      <div className="flex-1 overflow-auto p-4">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {error.message}
          </div>
        )}
        {printError && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {printError}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="px-4 py-2.5 text-left w-8">
                    <input
                      type="checkbox"
                      checked={allOnPageSelected}
                      onChange={toggleSelectAll}
                      className="size-3.5 rounded border-border accent-primary"
                    />
                  </th>
                  {(
                    [
                      ["reservation_no", "Reservation No."],
                      ["partner_name", "Sponsor"],
                      ["checkin_date", "Check-in"],
                      ["checkout_date", "Check-out"],
                      ["state", "State"],
                    ] as const
                  ).map(([field, label]) => (
                    <th key={field} aria-sort={ariaSort(field, sortState)} className={TH}>
                      <SortHeader field={field} state={sortState} onSort={onSort}>
                        {label}
                      </SortHeader>
                    </th>
                  ))}
                  <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading
                  ? Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                  : items.map((r) => (
                      <tr
                        key={r.id}
                        onClick={() => openReservation(r.id)}
                        className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                      >
                        <td className="px-4 py-3" onClick={(e) => e.stopPropagation()}>
                          <input
                            type="checkbox"
                            checked={selectedIds.has(r.id)}
                            onChange={() => toggleSelected(r.id)}
                            className="size-3.5 rounded border-border accent-primary"
                          />
                        </td>
                        <td className="px-4 py-3 font-medium text-foreground whitespace-nowrap">{r.reservation_no}</td>
                        {/* Empty for a non-study-related booking made without a
                            sponsor — show a dash rather than a blank cell. */}
                        <td className="px-4 py-3 text-foreground">
                          {r.partner_name || <span className="text-muted-foreground">—</span>}
                        </td>
                        <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">{formatDate(r.checkin_date)}</td>
                        <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">{formatDate(r.checkout_date)}</td>
                        <td className="px-4 py-3">
                          <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-medium", STATE_CLASSES[r.state])}>
                            {RESERVATION_STATE_LABELS[r.state]}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right" onClick={(e) => e.stopPropagation()}>
                          <PermissionGate appId="facility" action="delete">
                            <button
                              onClick={() => openDeleteModal([r])}
                              aria-label={`Delete ${r.reservation_no}`}
                              title="Delete"
                              className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/5 transition-colors ml-auto"
                            >
                              <Trash2 className="size-3.5" />
                            </button>
                          </PermissionGate>
                        </td>
                      </tr>
                    ))}
              </tbody>
            </table>
          </div>
          {!loading && items.length === 0 && (
            <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
              <CalendarDays className="size-12 text-primary/20" />
              <p className="text-sm font-semibold text-foreground">No reservations found</p>
              <p className="text-xs text-muted-foreground">
                {filters.q
                  ? `Nothing matches “${filters.q}”. Try a different search or filter.`
                  : "Try a different filter or create your first reservation."}
              </p>
            </div>
          )}
          {!loading && totalPages > 1 && (
            <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
              <span>
                Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalItems)} of {totalItems}
              </span>
              <div className="flex items-center gap-1">
                <button
                  disabled={page <= 1}
                  onClick={() => changePage(page - 1)}
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronLeft className="size-3.5" />
                </button>
                <span className="px-2">{page} / {totalPages}</span>
                <button
                  disabled={page >= totalPages}
                  onClick={() => changePage(page + 1)}
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronRight className="size-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      <QuickReservationModal open={quickReserveOpen} onClose={() => setQuickReserveOpen(false)} />

      <Modal
        open={!!deleteTargets}
        onClose={() => setDeleteTargets(null)}
        title={
          deleteTargets && deleteTargets.length === 1
            ? "Delete Reservation"
            : `Delete ${deleteTargets?.length ?? 0} Reservations`
        }
      >
        <p className="text-sm text-muted-foreground">
          Are you sure you want to delete{" "}
          <strong>{deleteTargets?.map((r) => r.reservation_no).join(", ")}</strong>?
          This permanently removes the reservation and cancels every calendar
          event tied to {deleteTargets && deleteTargets.length === 1 ? "it" : "them"}.
          This action cannot be undone.
        </p>

        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {deleteError instanceof ApiError ? deleteError.message : "Failed to delete."}
          </div>
        )}

        {deleteResult && deleteResult.failed.length > 0 && (
          <div className="mt-3 flex flex-col gap-1.5 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2.5 text-xs text-destructive">
            <span className="font-medium">
              {deleteResult.deleted_ids.length} deleted, {deleteResult.failed.length} could not be deleted:
            </span>
            <ul className="flex flex-col gap-0.5 pl-4 list-disc">
              {deleteResult.failed.map((f) => {
                const target = deleteTargets?.find((r) => r.id === f.id);
                return (
                  <li key={f.id}>
                    {target?.reservation_no ?? f.id} — {f.reason}
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setDeleteTargets(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            {deleteResult ? "Close" : "Cancel"}
          </button>
          {/* Hidden once a result has come back — a partial failure never
              auto-closes the modal (see onSuccess above), and re-clicking
              Delete would resend the whole original list, including the
              ones already removed. The reported failures are the final
              word for this attempt; fixing one (e.g. cancelling its
              invoice) means starting a fresh delete from the list. */}
          {!deleteResult && (
            <button
              onClick={handleDeleteConfirm}
              disabled={deleting}
              className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
            >
              {deleting && <Loader2 className="size-3.5 animate-spin" />}
              Delete
            </button>
          )}
        </div>
      </Modal>
    </div>
  );
}
