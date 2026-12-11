"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownAZ, ArrowUpAZ } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  FilterCheck,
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
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  MAINTENANCE_TYPE_LABELS,
  PRIORITY_LABELS,
  REQUEST_SORT_FIELDS,
  bulkDeleteRequests,
  fetchCategories,
  fetchEquipmentOptions,
  fetchRequestList,
  fetchStages,
  type MaintenanceType,
} from "@/lib/maintenance";

const FILTER_DEFAULTS = {
  to_do: true,
  blocked: false,
  high_priority: false,
  unscheduled: false,
  cancelled: false,
  category_id: "",
  equipment_id: "",
  maintenance_type: "" as MaintenanceType | "",
  // Empty means "no explicit sort" — the backend's own default order
  // (request date, newest first) rather than this page forcing a field.
  sort: "",
  dir: "desc" as "asc" | "desc",
  page: 1,
};

const PAGE_SIZE = 25;

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function RequestsListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);

  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.maintenance.categories(),
    queryFn: fetchCategories,
  });
  const { data: stages = [] } = useQuery({
    queryKey: queryKeys.maintenance.stages(),
    queryFn: fetchStages,
  });
  const { data: equipmentOptions = [] } = useQuery({
    queryKey: queryKeys.maintenance.equipment.options({ limit: 100 }),
    queryFn: () => fetchEquipmentOptions({ limit: 100 }),
  });

  const params = {
    to_do: filters.to_do || undefined,
    blocked: filters.blocked || undefined,
    high_priority: filters.high_priority || undefined,
    unscheduled: filters.unscheduled || undefined,
    cancelled: filters.cancelled || undefined,
    category_id: filters.category_id || undefined,
    equipment_id: filters.equipment_id || undefined,
    maintenance_type: filters.maintenance_type || undefined,
    // Omitted entirely (not just blank) when no field is chosen, so the
    // backend's own default order applies rather than this page forcing one.
    sort: filters.sort ? (filters.dir === "desc" ? `-${filters.sort}` : filters.sort) : undefined,
    page: filters.page,
    size: PAGE_SIZE,
  };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.maintenance.requests.list(params),
    queryFn: () => fetchRequestList(params),
  });

  const rows = data?.items ?? [];
  const allOnPageSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const stageById = new Map(stages.map((s) => [s.id, s]));
  const equipmentById = new Map(equipmentOptions.map((e) => [e.id, e]));
  const categoryById = new Map(categories.map((c) => [c.id, c]));

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };

  const deleteMutation = useMutation({
    mutationFn: () => bulkDeleteRequests([...selected]),
    onSuccess: () => {
      setSelected(new Set());
      setConfirmOpen(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.maintenance.requests.all() });
    },
  });

  return (
    <>
      <ListPage
        title="Maintenance Requests"
        crumbs={[{ label: "Maintenance", href: "/maintenance" }]}
        actions={
          <div className="flex items-center gap-2">
            {selected.size > 0 && (
              <PermissionGate appId="maintenance" action="delete">
                <GhostButton onClick={() => setConfirmOpen(true)}>
                  Delete ({selected.size})
                </GhostButton>
              </PermissionGate>
            )}
            <PermissionGate appId="maintenance" action="create">
              <Link href="/maintenance/requests/new">
                <PrimaryButton>New Request</PrimaryButton>
              </Link>
            </PermissionGate>
          </div>
        }
        filters={
          <>
            <FilterCheck
              label="To do"
              checked={filters.to_do}
              onChange={(v) => changeFilters({ to_do: v, page: 1 })}
            />
            <FilterCheck
              label="Blocked"
              checked={filters.blocked}
              onChange={(v) => changeFilters({ blocked: v, page: 1 })}
            />
            <FilterCheck
              label="High priority"
              checked={filters.high_priority}
              onChange={(v) => changeFilters({ high_priority: v, page: 1 })}
            />
            <FilterCheck
              label="Unscheduled"
              checked={filters.unscheduled}
              onChange={(v) => changeFilters({ unscheduled: v, page: 1 })}
            />
            <FilterCheck
              label="Cancelled"
              checked={filters.cancelled}
              onChange={(v) => changeFilters({ cancelled: v, page: 1 })}
            />
            <SearchableSelect
              className="sm:w-44"
              value={filters.category_id}
              onChange={(id) => changeFilters({ category_id: id, page: 1 })}
              options={[
                { value: "", label: "All categories" },
                ...categories.map((c) => ({ value: c.id, label: c.name })),
              ]}
              placeholder="All categories"
            />
            <FilterSelect
              value={filters.maintenance_type}
              onChange={(e) =>
                changeFilters({ maintenance_type: e.target.value as MaintenanceType, page: 1 })
              }
              aria-label="Type"
            >
              <option value="">Corrective & Preventive</option>
              <option value="corrective">Corrective</option>
              <option value="preventive">Preventive</option>
            </FilterSelect>
            <FilterSelect
              value={filters.sort}
              onChange={(e) => changeFilters({ sort: e.target.value, page: 1 })}
              aria-label="Sort by"
            >
              <option value="">Sort: Request Date</option>
              {REQUEST_SORT_FIELDS.map((f) => (
                <option key={f.value} value={f.value}>
                  Sort: {f.label}
                </option>
              ))}
            </FilterSelect>
            {filters.sort !== "" && (
              <button
                type="button"
                onClick={() => changeFilters({ dir: filters.dir === "asc" ? "desc" : "asc" })}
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
          </>
        }
        footer={
          data ? (
            <Pager
              page={data.page}
              pages={data.pages}
              size={data.size}
              total={data.total}
              onPage={(page) => changeFilters({ page })}
              busy={isFetching}
              noun="requests"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {messageFor(error)}
          </div>
        )}

        {filters.equipment_id && (
          <div className="flex items-center justify-between border-b border-border bg-muted/20 px-6 py-2 text-xs text-muted-foreground">
            <span>
              Filtered to {equipmentById.get(filters.equipment_id)?.asset_number || "one equipment"}
            </span>
            <button
              onClick={() => changeFilters({ equipment_id: "", page: 1 })}
              className="text-primary hover:underline"
            >
              Clear
            </button>
          </div>
        )}

        <ListTable
          minWidth="min-w-[1100px]"
          head={
            <>
              <Th className="w-10">
                <input
                  type="checkbox"
                  checked={allOnPageSelected}
                  onChange={() =>
                    setSelected((prev) => {
                      const next = new Set(prev);
                      if (allOnPageSelected) rows.forEach((r) => next.delete(r.id));
                      else rows.forEach((r) => next.add(r.id));
                      return next;
                    })
                  }
                  aria-label="Select all on this page"
                  className="size-3.5 cursor-pointer"
                />
              </Th>
              <Th>Subject</Th>
              <Th>Equipment</Th>
              <Th>Category</Th>
              <Th>Type</Th>
              <Th>Stage</Th>
              <Th>Priority</Th>
              <Th>Request Date</Th>
              <Th>Scheduled Date</Th>
            </>
          }
        >
          {rows.map((r) => {
            const equipment = equipmentById.get(r.equipment_id);
            const stage = stageById.get(r.stage_id);
            const category = r.category_id ? categoryById.get(r.category_id) : undefined;
            return (
              <Tr key={r.id} highlight={selected.has(r.id)}>
                <Td>
                  <input
                    type="checkbox"
                    checked={selected.has(r.id)}
                    onChange={() =>
                      setSelected((prev) => {
                        const next = new Set(prev);
                        if (next.has(r.id)) next.delete(r.id);
                        else next.add(r.id);
                        return next;
                      })
                    }
                    aria-label={`Select ${r.name}`}
                    className="size-3.5 cursor-pointer"
                  />
                </Td>
                <Td>
                  <Link
                    href={`/maintenance/requests/${r.id}`}
                    className="text-primary underline-offset-2 hover:underline"
                  >
                    {r.name}
                  </Link>
                  {r.archive && (
                    <span className="ml-2">
                      <StatusPill tone="neutral">Cancelled</StatusPill>
                    </span>
                  )}
                </Td>
                <Td className="font-mono text-xs">{equipment?.asset_number || "—"}</Td>
                <Td>{category?.name ?? "—"}</Td>
                <Td>{MAINTENANCE_TYPE_LABELS[r.maintenance_type]}</Td>
                <Td>{stage?.name ?? "—"}</Td>
                <Td>
                  {r.priority === 3 ? (
                    <StatusPill tone="warn">{PRIORITY_LABELS[r.priority]}</StatusPill>
                  ) : (
                    PRIORITY_LABELS[r.priority] ?? r.priority
                  )}
                </Td>
                <Td>{r.request_date}</Td>
                <Td>{r.schedule_date ? new Date(r.schedule_date).toLocaleString() : "—"}</Td>
              </Tr>
            );
          })}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={9} align="center">
                <span className="text-muted-foreground">No requests found.</span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} request${selected.size === 1 ? "" : "s"}?`}
        message="This cannot be undone. Consider Cancel instead if you want to keep the record."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ? messageFor(deleteMutation.error) : undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => setConfirmOpen(false)}
      />
    </>
  );
}

export function RequestsListContent() {
  return (
    <PermissionGate appId="maintenance" action="read" fallback={<AccessDenied />}>
      <RequestsListInner />
    </PermissionGate>
  );
}
