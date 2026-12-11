"use client";

/**
 * The Cost Estimate worklist.
 *
 * `CostEstimateListItem` carries only `cost_type_id`/`partner_id` — no
 * denormalized names — so Study Type is resolved from a single small
 * `fetchCostTypes()` list (also needed by the detail page for `is_pk`), and
 * Customer names are resolved per visible row with `useQueries`, the same
 * batching pattern `facility/components/SchedulerGrid.tsx` already uses for
 * a page of per-row lookups.
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { Calculator, Plus, Trash2 } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  EmptyState,
  FilterInput,
  FilterSelect,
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
import { getPartner } from "@/lib/partners";
import {
  bulkDeleteCostEstimates,
  fetchCostEstimates,
  fetchCostTypes,
  type CostEstimateState,
} from "@/lib/pt-costing";
import { useUrlFilters } from "@/lib/use-url-filters";

const PAGE_SIZES = [25, 50, 100];

const FILTER_DEFAULTS = {
  search: "",
  state: "" as "" | CostEstimateState | "any",
  page: 1,
};

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

const STATE_TONE: Record<CostEstimateState, "neutral" | "good" | "warn"> = {
  draft: "neutral",
  locked: "good",
  cancel: "warn",
};

function CostEstimateListContent() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { filters, setFilters, reset } = useUrlFilters(FILTER_DEFAULTS);
  const [size, setSize] = useState(PAGE_SIZES[0]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const isFiltered = filters.search !== "" || filters.state !== "";

  const params = {
    search: filters.search || undefined,
    state: filters.state === "" || filters.state === "any" ? undefined : filters.state,
    page: filters.page,
    size,
  };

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
    queryKey: queryKeys.ptCosting.estimates.list(params),
    queryFn: () => fetchCostEstimates(params),
  });
  const estimates = page?.items ?? [];

  const { data: costTypes = [] } = useQuery({
    queryKey: queryKeys.ptCosting.costTypes(),
    queryFn: fetchCostTypes,
    staleTime: 5 * 60 * 1000,
  });
  const costTypeName = (id: string) => costTypes.find((t) => t.id === id)?.name ?? "—";

  const partnerIds = [...new Set(estimates.map((e) => e.partner_id).filter((id): id is string => !!id))];
  const partnerQueries = useQueries({
    queries: partnerIds.map((id) => ({
      queryKey: queryKeys.partners.detail(id),
      queryFn: () => getPartner(id),
      staleTime: 5 * 60 * 1000,
    })),
  });
  const partnerName = (id: string | null) => {
    if (!id) return "—";
    const idx = partnerIds.indexOf(id);
    return partnerQueries[idx]?.data?.name ?? "—";
  };

  const {
    mutate: deleteSelected,
    isPending: deleting,
    error: deleteError,
  } = useMutation({
    mutationFn: () => bulkDeleteCostEstimates([...selected]),
    onSuccess: () => {
      resetSelection();
      setConfirmingDelete(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.ptCosting.estimates.all() });
    },
  });

  const allOnPageSelected = estimates.length > 0 && estimates.every((e) => selected.has(e.id));

  function toggleAll() {
    setSelected(allOnPageSelected ? new Set() : new Set(estimates.map((e) => e.id)));
  }

  function toggleOne(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const deleteLabel = selected.size === 1 ? "this estimate" : `these ${selected.size} estimates`;

  return (
    <ListPage
      title="Cost Estimates"
      crumbs={[{ label: "Cost Estimate", href: "/pt-costing/cost-estimates" }]}
      scrollKey={filters.page}
      actions={
        <div className="flex items-center gap-2">
          {selected.size > 0 && (
            <PermissionGate appId="pt_costing" action="delete">
              <button
                onClick={() => setConfirmingDelete(true)}
                disabled={deleting}
                className="flex h-8 items-center gap-1.5 rounded-md border border-destructive/40 px-3 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60"
              >
                <Trash2 className="h-3.5 w-3.5" />
                {deleting ? "Deleting…" : `Delete (${selected.size})`}
              </button>
            </PermissionGate>
          )}
          <PermissionGate appId="pt_costing" action="create">
            <PrimaryButton onClick={() => router.push("/pt-costing/cost-estimates/new")}>
              <Plus className="h-3.5 w-3.5" />
              New Estimate
            </PrimaryButton>
          </PermissionGate>
        </div>
      }
      filters={
        <>
          <FilterInput
            placeholder="Number, description or customer…"
            value={filters.search}
            onChange={(e) => updateFilters({ search: e.target.value })}
            aria-label="Search"
          />
          <FilterSelect
            value={filters.state}
            onChange={(e) =>
              updateFilters({ state: e.target.value as typeof filters.state })
            }
            aria-label="State"
          >
            <option value="">Draft &amp; Locked</option>
            <option value="draft">Draft</option>
            <option value="locked">Locked</option>
            <option value="any">All (incl. cancelled)</option>
          </FilterSelect>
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
            noun="estimates"
          />
        )
      }
    >
      {isLoading ? (
        <div className="p-6 text-sm text-muted-foreground">Loading estimates…</div>
      ) : isError ? (
        <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
          Could not load cost estimates.
        </div>
      ) : estimates.length === 0 ? (
        <EmptyState
          icon={<Calculator className="h-6 w-6 text-muted-foreground" />}
          title="No cost estimates match these filters."
        />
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
              <Th>Study Type</Th>
              <Th>Customer</Th>
              <Th>State</Th>
              <Th align="right">Net Total</Th>
              <Th align="right">Revision</Th>
              <Th>Created</Th>
            </>
          }
        >
          {estimates.map((estimate) => (
            <Tr key={estimate.id}>
              <Td>
                <input
                  type="checkbox"
                  aria-label={`Select ${estimate.name}`}
                  checked={selected.has(estimate.id)}
                  onChange={() => toggleOne(estimate.id)}
                />
              </Td>
              <Td>
                <Link
                  href={`/pt-costing/cost-estimates/${estimate.id}`}
                  className="font-mono text-xs text-primary hover:underline"
                >
                  {estimate.name || "(not built)"}
                </Link>
              </Td>
              <Td>{costTypeName(estimate.cost_type_id)}</Td>
              <Td>{partnerName(estimate.partner_id)}</Td>
              <Td>
                <StatusPill tone={STATE_TONE[estimate.state]}>{estimate.state}</StatusPill>
              </Td>
              <Td align="right">
                <span className="tabular-nums">{Number(estimate.net_total).toFixed(2)}</span>
              </Td>
              <Td align="right">{estimate.revision_number}</Td>
              <Td>
                <span className="text-xs text-muted-foreground">
                  {new Date(estimate.created_at).toLocaleDateString()}
                </span>
              </Td>
            </Tr>
          ))}
        </ListTable>
      )}

      <ConfirmDialog
        open={confirmingDelete}
        title="Delete cost estimates"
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

export default function CostEstimateListPage() {
  return (
    <PermissionGate appId="pt_costing" action="read" fallback={<AccessDenied />}>
      <CostEstimateListContent />
    </PermissionGate>
  );
}
