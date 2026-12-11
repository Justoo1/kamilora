"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";

import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { getSpeciesList } from "@/lib/hr";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { rememberRecordIds } from "@/lib/record-pager";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  ageLabel,
  formatWeight,
  getSpeciesPolicies,
  getTestSystems,
  type TestSystemSort,
} from "@/lib/test-management";
import { ANIMAL_PAGER_SCOPE } from "@/lib/veterinary";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader, ariaSort } from "@/components/shared/SortHeader";
import {
  Blank,
  EmptyState,
  ErrorState,
  PageHeader,
  TableSkeleton,
} from "@/app/(dashboard)/tests/components/shared";

const PAGE_SIZE = 25;

/* Veterinary Care's way to an animal without a case or a detour through Test
   System Management (user feedback, 2026-11-19): the colony, searched the way
   that module's list is, each row opening the animal's Timeline and Records
   here. The animals are Test System Management's, so the list is read from
   its endpoint; the read right comes with every Veterinary Care group. */
const COLUMNS: { key: TestSystemSort; label: string }[] = [
  { key: "name", label: "ID Number" },
  { key: "species", label: "Species" },
  { key: "sex", label: "Sex" },
  { key: "age", label: "Age in years" },
  { key: "current_weight", label: "Current Weight" },
];

const SCOPES = [
  { value: "alive", label: "Alive" },
  { value: "all", label: "All" },
] as const;

const FILTER_DEFAULTS = {
  q: "",
  scope: "alive",
  species_id: "",
  sort: "",
  dir: "asc" as SortDir,
  page: 1,
};

export function AnimalListContent() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const scope = filters.scope === "all" ? "all" : "alive";
  const sortState = { sort: filters.sort, dir: filters.dir };

  const query = {
    page: filters.page,
    size: PAGE_SIZE,
    q: filters.q || undefined,
    species_id: filters.species_id || undefined,
    alive_only: scope === "alive",
    include_archived: scope === "all",
    sort: sortParam(filters.sort, filters.dir),
  };
  const { data, isLoading, isError, isFetching } = useQuery({
    queryKey: queryKeys.testManagement.list(query),
    queryFn: () => getTestSystems(query),
    placeholderData: keepPreviousData,
  });

  const species = useQuery({ queryKey: queryKeys.hr.species(), queryFn: () => getSpeciesList() });
  const policies = useQuery({
    queryKey: queryKeys.testManagement.policies(),
    queryFn: getSpeciesPolicies,
  });
  const speciesOptions = [
    { value: "", label: "Any species" },
    ...(species.data ?? [])
      .map((s) => ({
        value: s.id,
        label: policies.data?.find((p) => p.species_id === s.id)?.display_name || s.name,
      }))
      .sort((a, b) => a.label.localeCompare(b.label)),
  ];

  const items = data?.items ?? [];
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const hrefFor = (id: string) => `/veterinary/animals/${id}`;
  // So the animal's page can step to the next and previous of this page.
  const remember = (id: string) => rememberRecordIds(ANIMAL_PAGER_SCOPE, items.map((item) => item.id), id);
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });

  return (
    <div className="p-6">
      <PageHeader title="Animals" subtitle={total > 0 ? `${total} on record` : undefined} />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative min-w-[200px] flex-1">
          <Search className="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
            placeholder="ID number, chip ID or PO number"
            aria-label="Search animals"
            maxLength={100}
            className="w-full rounded-lg border border-border bg-background py-1.5 pl-8 pr-3 text-sm"
          />
        </div>
        <div className="flex rounded-lg border border-border p-0.5">
          {SCOPES.map((option) => (
            <button
              key={option.value}
              type="button"
              onClick={() => setFilters({ scope: option.value, page: 1 })}
              className={cn(
                "rounded-md px-2.5 py-1 text-xs font-medium",
                scope === option.value
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {option.label}
            </button>
          ))}
        </div>
        <label htmlFor="vet-animal-species" className="sr-only">
          Species
        </label>
        <SearchableSelect
          id="vet-animal-species"
          value={filters.species_id}
          onChange={(value) => setFilters({ species_id: value, page: 1 })}
          options={speciesOptions}
          placeholder="Any species"
          className="w-44"
        />
      </div>

      {isLoading ? <TableSkeleton /> : null}
      {isError ? <ErrorState message="Could not load the animals." /> : null}

      {data && items.length === 0 ? (
        <EmptyState
          title="Nothing matches"
          detail={
            filters.q || filters.species_id || scope !== "alive"
              ? "Clear the search and filters to see every animal."
              : "No animals on record yet."
          }
        />
      ) : null}

      {items.length > 0 ? (
        <div
          className={cn(
            "overflow-x-auto rounded-xl border border-border transition-opacity",
            isFetching && "opacity-60",
          )}
          aria-busy={isFetching}
        >
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40 text-left text-xs uppercase tracking-wide text-muted-foreground">
                {COLUMNS.map((column) => (
                  <th
                    key={column.key}
                    className="px-3 py-2 font-medium whitespace-nowrap"
                    aria-sort={ariaSort(column.key, sortState)}
                  >
                    <SortHeader field={column.key} state={sortState} onSort={onSort}>
                      <span className="uppercase">{column.label}</span>
                    </SortHeader>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr
                  key={item.id}
                  onClick={(e) => {
                    if ((e.target as HTMLElement).closest("a")) return;
                    remember(item.id);
                    router.push(hrefFor(item.id));
                  }}
                  className="cursor-pointer border-b border-border last:border-0 hover:bg-muted/30"
                >
                  <td className="px-3 py-2 whitespace-nowrap">
                    <Link
                      href={hrefFor(item.id)}
                      onClick={() => remember(item.id)}
                      className="font-medium text-foreground hover:text-primary hover:underline"
                    >
                      {item.name}
                    </Link>
                  </td>
                  <td className="px-3 py-2">{item.species?.name ?? <Blank />}</td>
                  <td className="px-3 py-2 capitalize">{item.sex ?? <Blank />}</td>
                  <td className="px-3 py-2">{ageLabel(item) || <Blank />}</td>
                  <td className="px-3 py-2 tabular-nums">
                    {formatWeight(item.current_weight_grams, item.weight_unit) || <Blank />}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {pages > 1 ? (
        <div className="mt-4 flex items-center justify-between text-sm">
          <span className="text-muted-foreground">
            Page {filters.page} of {pages}
          </span>
          <div className="flex gap-1">
            <button
              type="button"
              onClick={() => setFilters({ page: Math.max(1, filters.page - 1) })}
              disabled={filters.page === 1}
              className="rounded-lg border border-border p-1.5 disabled:opacity-40"
              aria-label="Previous page"
            >
              <ChevronLeft className="size-4" />
            </button>
            <button
              type="button"
              onClick={() => setFilters({ page: Math.min(pages, filters.page + 1) })}
              disabled={filters.page === pages}
              className="rounded-lg border border-border p-1.5 disabled:opacity-40"
              aria-label="Next page"
            >
              <ChevronRight className="size-4" />
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
