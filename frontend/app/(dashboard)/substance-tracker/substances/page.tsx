"use client";

/**
 * The substance registers.
 *
 * One screen for what the legacy system had four of — test substance, reagent,
 * controlled substance and veterinary medicine were four near-identical models
 * with four near-identical screens, reachable only from a dashboard tile. The
 * register is a filter here, not a separate page.
 *
 * Two columns exist because the legacy register could not answer the questions
 * behind them: how much is actually left (its stored figure ignored usage
 * recorded before a study was attached), and how many containers are out right
 * now (an open checkout was indistinguishable from a completed one).
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { AlertTriangle, ArrowDownAZ, ArrowUpAZ, Loader2, PackageOpen, Plus, Printer, ScanLine, Trash2, Upload } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  DEA_SCHEDULE_LABELS,
  SUBSTANCE_KINDS,
  SUBSTANCE_KIND_LABELS,
  SUBSTANCE_SORT_FIELDS,
  bulkDeleteSubstances,
  fetchReferenceValues,
  fetchSubstanceLabelsBulkBlob,
  fetchSubstances,
  scanSubstance,
  type SubstanceKind,
} from "@/lib/substance-tracker";
import { useUrlFilters } from "@/lib/use-url-filters";

const PAGE_SIZES = [25, 50, 100];

const FILTER_DEFAULTS = {
  kind: "" as SubstanceKind | "",
  q: "",
  disposed: "" as "" | "true" | "false",
  include_inactive: false,
  // Empty means "no explicit sort" — the backend's own default order
  // (date received, newest first) rather than this page forcing a field.
  sort: "",
  dir: "desc" as "asc" | "desc",
  page: 1,
};

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

/**
 * Resolve a scanned barcode to its substance.
 *
 * Inline rather than its own route: `/substances/scan` would be matched by the
 * `[id]` segment and looked up as a substance id, which 404s with a confusing
 * message. A query on this page has no such collision, and a scanner at a bench
 * is usually pointed at a list anyway.
 */
function ScanBox() {
  const router = useRouter();
  const [barcode, setBarcode] = useState("");
  const [error, setError] = useState<string | null>(null);

  const scan = useMutation({
    mutationFn: (value: string) => scanSubstance(value),
    onSuccess: (substance) =>
      router.push(`/substance-tracker/substances/${substance.id}`),
    onError: () =>
      setError(`Nothing in the register carries the barcode ${barcode}.`),
  });

  return (
    <form
      className="flex items-center gap-1.5"
      onSubmit={(e) => {
        e.preventDefault();
        setError(null);
        if (barcode.trim()) scan.mutate(barcode.trim());
      }}
    >
      <ScanLine className="h-3.5 w-3.5 text-muted-foreground" />
      <input
        value={barcode}
        onChange={(e) => {
          setBarcode(e.target.value);
          setError(null);
        }}
        placeholder="Scan or type a barcode"
        aria-label="Scan a barcode"
        className="h-7 w-48 rounded-md border border-border bg-background px-2 text-xs"
      />
      {error && <span className="text-xs text-destructive">{error}</span>}
    </form>
  );
}

function SubstanceRegisterContent() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { filters, setFilters, reset } = useUrlFilters(FILTER_DEFAULTS);
  const [size, setSize] = useState(PAGE_SIZES[0]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [printing, setPrinting] = useState(false);
  const [printError, setPrintError] = useState<string | null>(null);

  const isFiltered =
    filters.kind !== "" ||
    filters.q !== "" ||
    filters.disposed !== "" ||
    filters.include_inactive ||
    filters.sort !== "";

  const params = {
    kind: filters.kind || undefined,
    q: filters.q || undefined,
    disposed: filters.disposed === "" ? undefined : filters.disposed === "true",
    include_inactive: filters.include_inactive || undefined,
    // Omitted entirely (not just blank) when no field is chosen, so the
    // backend's own default order applies rather than this page forcing one.
    sort: filters.sort ? (filters.dir === "desc" ? `-${filters.sort}` : filters.sort) : undefined,
    page: filters.page,
    size,
  };

  // Selection is page/filter-local: changing either replaces the visible rows,
  // so carrying ids forward would let a user bulk-delete records they can no
  // longer see.
  function resetSelection() {
    setSelected(new Set());
  }

  function updateFilters(patch: Partial<typeof FILTER_DEFAULTS>) {
    setFilters({ ...patch, page: 1 });
    resetSelection();
  }

  const {
    data: page,
    isLoading,
    isError,
    isFetching,
  } = useQuery({
    queryKey: queryKeys.substanceTracker.substances.list(params),
    queryFn: () => fetchSubstances(params),
  });
  const substances = page?.items ?? [];

  const { data: locations = [] } = useQuery({
    queryKey: queryKeys.substanceTracker.referenceValues("storage_location"),
    queryFn: () => fetchReferenceValues({ domain: "storage_location" }),
    staleTime: 5 * 60 * 1000,
  });
  const locationName = (id: string | null) =>
    id ? (locations.find((l) => l.id === id)?.label ?? "—") : "—";

  const {
    mutate: deleteSelected,
    isPending: deleting,
    error: deleteError,
  } = useMutation({
    mutationFn: () =>
      bulkDeleteSubstances([...selected], "Bulk deleted via list"),
    onSuccess: () => {
      resetSelection();
      setConfirmingDelete(false);
      queryClient.invalidateQueries({
        queryKey: queryKeys.substanceTracker.substances.all(),
      });
    },
  });

  const allOnPageSelected =
    substances.length > 0 && substances.every((s) => selected.has(s.id));

  function toggleAll() {
    setSelected(allOnPageSelected ? new Set() : new Set(substances.map((s) => s.id)));
  }

  function toggleOne(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function printSelected() {
    setPrintError(null);
    setPrinting(true);
    // Open the tab synchronously, before the await, so popup blockers don't
    // eat it — the same reasoning as every other "print a PDF" action here.
    const win = window.open("", "_blank");
    try {
      const blob = await fetchSubstanceLabelsBulkBlob([...selected]);
      const url = URL.createObjectURL(blob);
      if (win) win.location.href = url;
      else window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      win?.close();
      setPrintError(messageFor(err));
    } finally {
      setPrinting(false);
    }
  }

  const today = new Date().toISOString().slice(0, 10);
  const deleteLabel =
    selected.size === 1 ? "this substance" : `these ${selected.size} substances`;

  return (
    <ListPage
      title="Substances"
      crumbs={[{ label: "Substance Tracker", href: "/substance-tracker/substances" }]}
      scrollKey={filters.page}
      actions={
        <div className="flex items-center gap-2">
          {selected.size > 0 && (
            <>
              <GhostButton onClick={printSelected} disabled={printing}>
                {printing ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Printer className="h-3.5 w-3.5" />
                )}
                Print barcode{selected.size > 1 ? "s" : ""}
              </GhostButton>
              <PermissionGate appId="substance_tracker" action="delete">
                <button
                  onClick={() => setConfirmingDelete(true)}
                  disabled={deleting}
                  className="flex h-8 items-center gap-1.5 rounded-md border border-destructive/40 px-3 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  {deleting ? "Deleting…" : `Delete (${selected.size})`}
                </button>
              </PermissionGate>
            </>
          )}
          <PermissionGate appId="substance_tracker" action="create">
            <div className="flex items-center gap-2">
              {/* Beside New Substance and gated the same way: an import is
                  that, many times over. */}
              <Link
                href="/substance-tracker/substances/import"
                className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-xs font-medium text-foreground hover:bg-muted/70"
              >
                <Upload className="h-3.5 w-3.5" />
                Import CSV
              </Link>
              <PrimaryButton
                onClick={() => router.push("/substance-tracker/substances/new")}
              >
                <Plus className="h-3.5 w-3.5" />
                New Substance
              </PrimaryButton>
            </div>
          </PermissionGate>
          <ScanBox />
        </div>
      }
      filters={
        <>
          <FilterSelect
            value={filters.kind}
            onChange={(e) =>
              updateFilters({ kind: e.target.value as SubstanceKind | "" })
            }
            aria-label="Register"
          >
            <option value="">All registers</option>
            {SUBSTANCE_KINDS.map((entry) => (
              <option key={entry.kind} value={entry.kind}>
                {entry.label}
              </option>
            ))}
          </FilterSelect>
          <FilterInput
            placeholder="Number, name, lot or barcode…"
            value={filters.q}
            onChange={(e) => updateFilters({ q: e.target.value })}
            aria-label="Search"
          />
          <FilterSelect
            value={filters.disposed}
            onChange={(e) =>
              updateFilters({ disposed: e.target.value as "" | "true" | "false" })
            }
            aria-label="Disposal"
          >
            <option value="">On the shelf and disposed</option>
            <option value="false">On the shelf</option>
            <option value="true">Disposed of</option>
          </FilterSelect>
          <FilterSelect
            value={filters.include_inactive ? "all" : "active"}
            onChange={(e) =>
              updateFilters({ include_inactive: e.target.value === "all" })
            }
            aria-label="Active / archived"
          >
            <option value="active">Active only</option>
            <option value="all">Active and archived</option>
          </FilterSelect>
          <FilterSelect
            value={filters.sort}
            onChange={(e) => updateFilters({ sort: e.target.value })}
            aria-label="Sort by"
          >
            <option value="">Sort: Date received, newest first</option>
            {SUBSTANCE_SORT_FIELDS.map((f) => (
              <option key={f.value} value={f.value}>
                Sort: {f.label}
              </option>
            ))}
          </FilterSelect>
          {filters.sort !== "" && (
            <button
              type="button"
              onClick={() => updateFilters({ dir: filters.dir === "asc" ? "desc" : "asc" })}
              aria-label={filters.dir === "asc" ? "Ascending" : "Descending"}
              title={filters.dir === "asc" ? "Ascending — click for descending" : "Descending — click for ascending"}
              className="flex h-8 w-8 items-center justify-center rounded-md border border-transparent bg-muted/70 text-muted-foreground hover:bg-muted"
            >
              {filters.dir === "asc" ? (
                <ArrowUpAZ className="h-3.5 w-3.5" />
              ) : (
                <ArrowDownAZ className="h-3.5 w-3.5" />
              )}
            </button>
          )}
          {isFiltered && (
            <button
              onClick={() => {
                reset();
                resetSelection();
              }}
              className="text-xs text-muted-foreground hover:text-foreground"
            >
              Clear
            </button>
          )}
        </>
      }
      footer={
        !isLoading &&
        page && (
          <Pager
            page={filters.page}
            pages={page.pages}
            size={size}
            total={page.total}
            busy={isFetching}
            onPage={(next) => {
              setFilters({ page: next });
              resetSelection();
            }}
            sizes={PAGE_SIZES}
            onSize={(next) => {
              setSize(next);
              setFilters({ page: 1 });
              resetSelection();
            }}
            noun="substances"
          />
        )
      }
    >
      {printError && (
        <div className="m-3 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {printError}
        </div>
      )}
      {isLoading ? (
        <div className="p-6 text-sm text-muted-foreground">Loading register…</div>
      ) : isError ? (
        <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
          Could not load the substance register.
        </div>
      ) : substances.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
          <PackageOpen className="h-6 w-6 text-muted-foreground" />
          <p className="text-sm text-muted-foreground">
            No substances match these filters.
          </p>
        </div>
      ) : (
        <ListTable
          head={
            <>
              <Th className="w-8">
                <input
                  type="checkbox"
                  aria-label="Select all"
                  checked={allOnPageSelected}
                  onChange={toggleAll}
                />
              </Th>
              <Th>Number</Th>
              <Th>Register</Th>
              <Th>Name</Th>
              <Th>Date received</Th>
              <Th>Location</Th>
              <Th>Expires</Th>
              <Th>Status</Th>
            </>
          }
        >
          {substances.map((substance) => {
            const expired =
              substance.expiration_date !== null &&
              substance.expiration_date <= today;
            return (
              <Tr key={substance.id}>
                <Td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${substance.number}`}
                    checked={selected.has(substance.id)}
                    onChange={() => toggleOne(substance.id)}
                  />
                </Td>
                <Td>
                  <Link
                    href={`/substance-tracker/substances/${substance.id}`}
                    className="font-mono text-xs text-primary hover:underline"
                  >
                    {substance.number}
                  </Link>
                </Td>
                <Td>
                  <span className="text-xs text-muted-foreground">
                    {SUBSTANCE_KIND_LABELS[substance.kind]}
                  </span>
                  {/* The schedule is shown in the register column because it is
                      the first thing anyone handling the container needs. */}
                  {substance.dea_schedule && (
                    <span className="ml-1.5">
                      <StatusPill tone="warn">
                        {DEA_SCHEDULE_LABELS[substance.dea_schedule]}
                      </StatusPill>
                    </span>
                  )}
                </Td>
                <Td>{substance.name ?? "—"}</Td>
                <Td>
                  <span className="text-xs text-muted-foreground">
                    {substance.date_received ?? "—"}
                  </span>
                </Td>
                <Td>
                  <span className="text-xs">
                    {locationName(substance.storage_location_id)}
                  </span>
                </Td>
                <Td>
                  {substance.expiration_date ? (
                    <span
                      className={
                        expired
                          ? "inline-flex items-center gap-1 text-xs text-destructive"
                          : "text-xs"
                      }
                    >
                      {expired && <AlertTriangle className="h-3 w-3" />}
                      {substance.expiration_date}
                    </span>
                  ) : (
                    <span className="text-xs text-muted-foreground">—</span>
                  )}
                </Td>
                <Td>
                  <StatusPill tone={substance.is_active ? "good" : "neutral"}>
                    {substance.is_active ? "Active" : "Inactive"}
                  </StatusPill>
                </Td>
              </Tr>
            );
          })}
        </ListTable>
      )}

      <ConfirmDialog
        open={confirmingDelete}
        title="Delete substances"
        message={`Delete ${deleteLabel}? This cannot be undone. A substance with custody history cannot be deleted — record its fate and disposition instead.`}
        confirmLabel="Delete"
        pending={deleting}
        error={deleteError ? messageFor(deleteError) : null}
        onCancel={() => setConfirmingDelete(false)}
        onConfirm={() => deleteSelected()}
      />
    </ListPage>
  );
}

export default function SubstanceRegisterPage() {
  return (
    <PermissionGate appId="substance_tracker" action="read" fallback={<AccessDenied />}>
      <SubstanceRegisterContent />
    </PermissionGate>
  );
}
