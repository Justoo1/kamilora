"use client";

/**
 * The chemical register.
 *
 * A single-model sibling of Substance Tracker's own register, minus the
 * custody ledger and the four-way kind split — Chemical Inventory owns one
 * model, so this list is the whole module's home screen.
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { ArrowDownAZ, ArrowUpAZ, Beaker, Loader2, Plus, Printer, Trash2, Upload } from "lucide-react";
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
  CHEMICAL_SORT_FIELDS,
  bulkDeleteChemicals,
  fetchChemicalLabelsBlob,
  fetchChemicals,
} from "@/lib/chem-inventory";
import { useUrlFilters } from "@/lib/use-url-filters";

const PAGE_SIZES = [25, 50, 100];

const FILTER_DEFAULTS = {
  q: "",
  active: "" as "" | "true" | "false",
  // Empty means "no explicit sort" — the backend's own default (newest
  // received first) rather than this page forcing a field on every request.
  sort: "",
  dir: "desc" as "asc" | "desc",
  page: 1,
};

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function ChemicalRegisterContent() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { filters, setFilters, reset } = useUrlFilters(FILTER_DEFAULTS);
  const [size, setSize] = useState(PAGE_SIZES[0]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [printing, setPrinting] = useState(false);
  const [printError, setPrintError] = useState<string | null>(null);

  const isFiltered = filters.q !== "" || filters.active !== "" || filters.sort !== "";

  const params = {
    q: filters.q || undefined,
    active: filters.active === "" ? undefined : filters.active === "true",
    // Omitted entirely (not just blank) when no field is chosen, so the
    // backend's own default order applies rather than this page forcing one.
    sort: filters.sort ? (filters.dir === "desc" ? `-${filters.sort}` : filters.sort) : undefined,
    page: filters.page,
    size,
  };

  // Selection is page/filter-local: changing either replaces the visible rows,
  // so carrying ids forward would let a user bulk-delete chemicals they can no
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
    queryKey: queryKeys.chemInventory.chemicals.list(params),
    queryFn: () => fetchChemicals(params),
  });
  const chemicals = page?.items ?? [];

  const {
    mutate: deleteSelected,
    isPending: deleting,
    error: deleteError,
  } = useMutation({
    mutationFn: () => bulkDeleteChemicals([...selected]),
    onSuccess: () => {
      resetSelection();
      setConfirmingDelete(false);
      queryClient.invalidateQueries({
        queryKey: queryKeys.chemInventory.chemicals.all(),
      });
    },
  });

  const allOnPageSelected =
    chemicals.length > 0 && chemicals.every((c) => selected.has(c.id));

  function toggleAll() {
    setSelected(allOnPageSelected ? new Set() : new Set(chemicals.map((c) => c.id)));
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
      const blob = await fetchChemicalLabelsBlob([...selected]);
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

  const deleteLabel =
    selected.size === 1 ? "this chemical" : `these ${selected.size} chemicals`;

  return (
    <ListPage
      title="Chemicals"
      crumbs={[{ label: "Chemical Inventory", href: "/chem-inventory/chemicals" }]}
      scrollKey={filters.page}
      actions={
        <div className="flex items-center gap-2">
          {selected.size > 0 && (
            <>
              <PermissionGate appId="chem_inventory" action="read">
                <GhostButton onClick={printSelected} disabled={printing}>
                  {printing ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Printer className="h-3.5 w-3.5" />
                  )}
                  Print barcode{selected.size > 1 ? "s" : ""}
                </GhostButton>
              </PermissionGate>
              <PermissionGate appId="chem_inventory" action="delete">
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
          <PermissionGate appId="chem_inventory" action="create">
            <div className="flex items-center gap-2">
              <Link
                href="/chem-inventory/chemicals/import"
                className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-xs font-medium text-foreground hover:bg-muted/70"
              >
                <Upload className="h-3.5 w-3.5" />
                Import CSV
              </Link>
              <PrimaryButton onClick={() => router.push("/chem-inventory/chemicals/new")}>
                <Plus className="h-3.5 w-3.5" />
                New Chemical
              </PrimaryButton>
            </div>
          </PermissionGate>
        </div>
      }
      filters={
        <>
          <FilterInput
            placeholder="Number, name or barcode…"
            value={filters.q}
            onChange={(e) => updateFilters({ q: e.target.value })}
            aria-label="Search"
          />
          <FilterSelect
            value={filters.active}
            onChange={(e) =>
              updateFilters({ active: e.target.value as "" | "true" | "false" })
            }
            aria-label="Active / archived"
          >
            <option value="">All</option>
            <option value="true">Active only</option>
            <option value="false">Archived only</option>
          </FilterSelect>
          <FilterSelect
            value={filters.sort}
            onChange={(e) => updateFilters({ sort: e.target.value })}
            aria-label="Sort by"
          >
            <option value="">Sort: Newest Received</option>
            {CHEMICAL_SORT_FIELDS.map((f) => (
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
            noun="chemicals"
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
          Could not load the chemical register.
        </div>
      ) : chemicals.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
          <Beaker className="h-6 w-6 text-muted-foreground" />
          <p className="text-sm text-muted-foreground">No chemicals match these filters.</p>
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
              <Th>Chemical Number</Th>
              <Th>Name</Th>
              <Th>Barcode</Th>
              <Th>Entered Date</Th>
              <Th>Department</Th>
              <Th>Active</Th>
            </>
          }
        >
          {chemicals.map((chemical) => (
            <Tr key={chemical.id}>
              <Td>
                <input
                  type="checkbox"
                  aria-label={`Select ${chemical.chemical_number}`}
                  checked={selected.has(chemical.id)}
                  onChange={() => toggleOne(chemical.id)}
                />
              </Td>
              <Td>
                <Link
                  href={`/chem-inventory/chemicals/${chemical.id}`}
                  className="font-mono text-xs text-primary hover:underline"
                >
                  {chemical.chemical_number}
                </Link>
              </Td>
              <Td>{chemical.name}</Td>
              <Td>
                <span className="font-mono text-xs text-muted-foreground">
                  {chemical.barcode}
                </span>
              </Td>
              <Td>
                <span className="text-xs text-muted-foreground">{chemical.entered_date}</span>
              </Td>
              <Td>
                <span className="text-xs text-muted-foreground">
                  {chemical.department ?? "—"}
                </span>
              </Td>
              <Td>
                <StatusPill tone={chemical.active ? "good" : "neutral"}>
                  {chemical.active ? "Active" : "Archived"}
                </StatusPill>
              </Td>
            </Tr>
          ))}
        </ListTable>
      )}

      <ConfirmDialog
        open={confirmingDelete}
        title="Delete chemicals"
        message={`Delete ${deleteLabel}? This cannot be undone.`}
        confirmLabel="Delete"
        pending={deleting}
        error={deleteError ? messageFor(deleteError) : null}
        onCancel={() => setConfirmingDelete(false)}
        onConfirm={() => deleteSelected()}
      />
    </ListPage>
  );
}

export default function ChemicalRegisterPage() {
  return (
    <PermissionGate appId="chem_inventory" action="read" fallback={<AccessDenied />}>
      <ChemicalRegisterContent />
    </PermissionGate>
  );
}
