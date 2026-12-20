"use client";

/**
 * Operator console → Plans: what a school pays and the limits it gets.
 * Search, filter, sort and page live in the URL. A plan a school is on, or
 * that has been invoiced, can't be deleted (make it inactive instead).
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import {
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  PERIOD_LABELS,
  PLAN_LIMITS,
  bulkDeletePlans,
  formatPrice,
  listPlans,
  type BulkDeleteFailure,
} from "@/lib/tenants";
import { toast } from "@/lib/toast";
import { useUrlFilters } from "@/lib/use-url-filters";

const PAGE_SIZE = 25;
const FILTER_DEFAULTS = { q: "", active: "", page: 1, sort: "", dir: "asc" as SortDir };
const CRUMBS = [{ label: "Operator", href: "/operator/schools" }];

const plural = (n: number) => `${n} plan${n === 1 ? "" : "s"}`;

export default function OperatorPlansPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkOpen, setBulkOpen] = useState(false);
  const [failed, setFailed] = useState<BulkDeleteFailure[]>([]);

  const params = {
    q: filters.q.trim() || undefined,
    active: filters.active === "" ? undefined : filters.active === "yes",
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.tenants.plans.list(params),
    queryFn: () => listPlans(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeletePlans([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setBulkOpen(false);
      setFailed(result.failed ?? []);
      if (result.deleted > 0) toast(`Deleted ${plural(result.deleted)}`);
      void queryClient.invalidateQueries({ queryKey: queryKeys.tenants.plans.all() });
    },
  });

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters({ page: 1, ...patch });
  };
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));

  const allOnPageSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) rows.forEach((r) => next.delete(r.id));
      else rows.forEach((r) => next.add(r.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const filtered = Boolean(filters.q.trim() || filters.active);

  return (
    <>
      <ListPage
        title="Plans"
        crumbs={CRUMBS}
        scrollKey={filters.page}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && (
              <GhostButton
                onClick={() => {
                  bulkMutation.reset();
                  setBulkOpen(true);
                }}
              >
                Delete ({selected.size})
              </GhostButton>
            )}
            <PrimaryButton onClick={() => router.push("/operator/plans/new")}>
              <Plus className="size-3.5" aria-hidden="true" />
              New plan
            </PrimaryButton>
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search code, name or description…"
              aria-label="Search plans"
              className="sm:w-72"
              maxLength={PLAN_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <FilterSelect
              aria-label="Active or inactive"
              value={filters.active}
              onChange={(e) => changeFilters({ active: e.target.value })}
            >
              <option value="">Active and inactive</option>
              <option value="yes">Active</option>
              <option value="no">Inactive</option>
            </FilterSelect>
          </>
        }
        footer={
          <Pager
            page={filters.page}
            pages={data?.pages ?? 1}
            size={PAGE_SIZE}
            total={data?.total ?? 0}
            busy={isFetching}
            noun={filtered ? "matching plans" : "plans"}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        }
      >
        {error && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the plans.")}
          </div>
        )}
        {failed.length > 0 && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <p className="font-medium">{failed.length} could not be deleted:</p>
            <ul className="mt-1 list-disc pl-5">
              {failed.map((f) => (
                <li key={f.id}>
                  {f.label}: {f.reason}
                </li>
              ))}
            </ul>
          </div>
        )}
        <ListTable
          minWidth="min-w-[920px]"
          head={
            <>
              <Th className="w-0">
                <input
                  type="checkbox"
                  aria-label="Select every plan on this page"
                  checked={allOnPageSelected}
                  onChange={toggleAll}
                  className="size-3.5"
                />
              </Th>
              <SortableTh field="sort" state={sortState} onSort={onSort}>Order</SortableTh>
              <SortableTh field="code" state={sortState} onSort={onSort}>Code</SortableTh>
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="period_months" state={sortState} onSort={onSort}>Billed</SortableTh>
              <SortableTh field="base_price" state={sortState} onSort={onSort}>Base price</SortableTh>
              <SortableTh field="per_student_price" state={sortState} onSort={onSort}>A student</SortableTh>
              <SortableTh field="public" state={sortState} onSort={onSort}>Sign-up</SortableTh>
              <SortableTh field="active" state={sortState} onSort={onSort}>Status</SortableTh>
              <Th align="right">Schools</Th>
            </>
          }
        >
          {rows.map((p) => (
            <Tr key={p.id} highlight={selected.has(p.id)}>
              <Td>
                <input
                  type="checkbox"
                  aria-label={`Select ${p.name}`}
                  checked={selected.has(p.id)}
                  onChange={() => toggleOne(p.id)}
                  className="size-3.5"
                />
              </Td>
              <Td>{p.sort}</Td>
              <Td className="font-mono text-xs">{p.code}</Td>
              <Td className="max-w-[16rem]">
                <Link
                  href={`/operator/plans/${p.id}`}
                  className="block truncate font-medium text-foreground hover:text-primary hover:underline"
                  title={p.name}
                >
                  {p.name}
                </Link>
              </Td>
              <Td className="whitespace-nowrap">{PERIOD_LABELS[p.period_months] ?? `${p.period_months} months`}</Td>
              <Td className="whitespace-nowrap">{formatPrice(p.base_price, p.currency)}</Td>
              <Td className="whitespace-nowrap">{formatPrice(p.per_student_price, p.currency)}</Td>
              <Td>{p.public ? <StatusPill tone="info">Offered</StatusPill> : <StatusPill>Not offered</StatusPill>}</Td>
              <Td>{p.active ? <StatusPill tone="good">Active</StatusPill> : <StatusPill>Inactive</StatusPill>}</Td>
              <Td align="right">{p.schools}</Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={10} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !error
                    ? "Loading plans…"
                    : filtered
                      ? "No plan matches these filters."
                      : "No plans yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={bulkOpen}
        title={`Delete ${plural(selected.size)}?`}
        message="Plans that a school is on, or that have been invoiced, are kept: make those inactive instead."
        confirmLabel="Delete"
        destructive
        pending={bulkMutation.isPending}
        error={bulkMutation.error ?? undefined}
        onConfirm={() => bulkMutation.mutate()}
        onCancel={() => setBulkOpen(false)}
      />
    </>
  );
}
