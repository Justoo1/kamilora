"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownAZ, ArrowUpAZ } from "lucide-react";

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
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  EQUIPMENT_SORT_FIELDS,
  bulkDeleteEquipment,
  fetchCategories,
  fetchEquipmentList,
  type EquipmentStatus,
} from "@/lib/maintenance";

const FILTER_DEFAULTS = {
  search: "",
  category_id: "",
  status: "in_service" as EquipmentStatus,
  // Empty means "no explicit sort" — the backend's own default order
  // (asset number) rather than this page forcing a field.
  sort: "",
  dir: "desc" as "asc" | "desc",
  page: 1,
};

const PAGE_SIZE = 25;

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function EquipmentListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);

  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.maintenance.categories(),
    queryFn: fetchCategories,
  });

  const params = {
    search: filters.search || undefined,
    category_id: filters.category_id || undefined,
    status: filters.status,
    // Omitted entirely (not just blank) when no field is chosen, so the
    // backend's own default order applies rather than this page forcing one.
    sort: filters.sort ? (filters.dir === "desc" ? `-${filters.sort}` : filters.sort) : undefined,
    page: filters.page,
    size: PAGE_SIZE,
  };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.maintenance.equipment.list(params),
    queryFn: () => fetchEquipmentList(params),
  });

  const rows = data?.items ?? [];
  const allOnPageSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };

  const deleteMutation = useMutation({
    mutationFn: () => bulkDeleteEquipment([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.maintenance.equipment.all() });
      if (result.failed.length > 0) {
        // Equipment with its own maintenance history is protected — surfaced
        // inline rather than silently dropped from the "deleted" count.
        window.alert(
          `${result.deleted_ids.length} deleted. ${result.failed.length} could not be deleted:\n` +
            result.failed.map((f) => f.reason).join("\n"),
        );
      }
    },
  });

  return (
    <>
      <ListPage
        title="Equipment"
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
              <Link href="/maintenance/equipment/new">
                <PrimaryButton>New Equipment</PrimaryButton>
              </Link>
            </PermissionGate>
          </div>
        }
        filters={
          <>
            <FilterInput
              value={filters.search}
              onChange={(e) => changeFilters({ search: e.target.value, page: 1 })}
              placeholder="Search asset #, name, serial, model…"
              aria-label="Search equipment"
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
              value={filters.status}
              onChange={(e) =>
                changeFilters({ status: e.target.value as EquipmentStatus, page: 1 })
              }
              aria-label="Status"
            >
              <option value="in_service">In Service</option>
              <option value="out_of_service">Out of Service</option>
              <option value="all">All</option>
            </FilterSelect>
            <FilterSelect
              value={filters.sort}
              onChange={(e) => changeFilters({ sort: e.target.value, page: 1 })}
              aria-label="Sort by"
            >
              <option value="">Sort: Asset Number</option>
              {EQUIPMENT_SORT_FIELDS.map((f) => (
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
              noun="equipment"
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
              <Th>Asset Number</Th>
              <Th>Name</Th>
              <Th>Category</Th>
              <Th>Serial Number</Th>
              <Th>Location</Th>
              <Th>In Pharmacy</Th>
              <Th>Next Maintenance</Th>
              <Th>Status</Th>
            </>
          }
        >
          {rows.map((e) => (
            <Tr key={e.id} highlight={selected.has(e.id)}>
              <Td>
                <input
                  type="checkbox"
                  checked={selected.has(e.id)}
                  onChange={() =>
                    setSelected((prev) => {
                      const next = new Set(prev);
                      if (next.has(e.id)) next.delete(e.id);
                      else next.add(e.id);
                      return next;
                    })
                  }
                  aria-label={`Select ${e.name}`}
                  className="size-3.5 cursor-pointer"
                />
              </Td>
              <Td className="font-mono">
                <Link
                  href={`/maintenance/equipment/${e.id}`}
                  className="text-primary underline-offset-2 hover:underline"
                >
                  {e.asset_number || "—"}
                </Link>
              </Td>
              <Td>{e.name}</Td>
              <Td>{categories.find((c) => c.id === e.category_id)?.name ?? "—"}</Td>
              <Td className="font-mono text-xs">{e.serial_no || "—"}</Td>
              <Td>{e.location || "—"}</Td>
              <Td>{e.use_in_pharmacy ? <StatusPill tone="info">Yes</StatusPill> : "—"}</Td>
              <Td>{e.next_action_date || "—"}</Td>
              <Td>
                {e.active ? (
                  <StatusPill tone="good">In Service</StatusPill>
                ) : (
                  <StatusPill tone="neutral">Out of Service</StatusPill>
                )}
              </Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={9} align="center">
                <span className="text-muted-foreground">No equipment found.</span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} equipment record${selected.size === 1 ? "" : "s"}?`}
        message="Equipment with any maintenance history cannot be deleted — mark it Out of Service instead. This only removes equipment with no history."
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

export function EquipmentListContent() {
  return (
    <PermissionGate appId="maintenance" action="read" fallback={<AccessDenied />}>
      <EquipmentListInner />
    </PermissionGate>
  );
}
