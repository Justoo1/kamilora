"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Plus, Search } from "lucide-react";

import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { getSpeciesList } from "@/lib/hr";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { useUrlFilters } from "@/lib/use-url-filters";
import { DateRangeFilter } from "@/components/shared/DateRangeFilter";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader, ariaSort } from "@/components/shared/SortHeader";
import {
  ageLabel,
  getSpeciesPolicies,
  getTestSystems,
  formatWeight,
  type Sex,
  type TestSystemSort,
} from "@/lib/test-management";
import {
  AvailabilityBadge,
  Blank,
  DateText,
  EmptyState,
  ErrorState,
  PageHeader,
  TableSkeleton,
  TestSystemLink,
  todayISO,
  useFormatDate,
} from "./shared";

const PAGE_SIZE = 25;

type Scope = "alive" | "all" | "due" | "available" | "deceased" | "archived";

/* The list opens on Alive, the colony as it stands, with All beside it and
   the rest after (Nii, 2026-11-08). Available for study is the living
   animals free to go on one: not on an open study, and past their species'
   rest days since the last; the Overview board's figures open it. It was
   "Available" until 2026-11-08, which read like Alive again (Nii). Deceased
   is the dead, found the way the living are: after the Odoo import most of
   a colony is history, and the old Active tab (not archived, dead or alive)
   said nothing about them (Nii, 2026-11-07: "what is active about a
   deceased animal?"). Archived is the archived only and All is everything:
   "Including archived" mixed the two and All hid the archived (QA,
   2026-10-12). */
const SCOPES: { value: Scope; label: string }[] = [
  { value: "alive", label: "Alive" },
  { value: "all", label: "All" },
  // What used to be a page of its own: the animals with a vaccination or
  // physical due in the next 30 days, overdue first. Read here, beside the
  // animal it concerns, and reached from the Overview's strip.
  { value: "due", label: "Needs attention" },
  { value: "available", label: "Available for study" },
  { value: "deceased", label: "Deceased" },
  { value: "archived", label: "Archived" },
];
const isScope = (v: string): v is Scope => SCOPES.some((s) => s.value === v);
const DUE_WINDOW_DAYS = 30;

/* The columns staff asked to keep (user feedback, 2026-11-19); location,
   status, chip ID, arrival and PO number are on the animal's page, and the
   search and the Arrived filter still find by them. Every column that is a
   field sorts, on the server: the list is paged, and a page sorted in the
   browser would order 25 animals and call it the colony. Date of Death shows
   on the Deceased tab only. */
const COLUMNS: { key: TestSystemSort | null; label: string; scopes?: Scope[] }[] = [
  { key: "name", label: "ID Number" },
  { key: "current_weight", label: "Current Weight" },
  { key: "species", label: "Species" },
  { key: "date_of_birth", label: "Date of Birth" },
  { key: "age", label: "Age in years" },
  { key: "date_of_death", label: "Date of Death", scopes: ["deceased"] },
  { key: "sex", label: "Sex" },
  { key: null, label: "Availability" },
  { key: "next_due", label: "Next due" },
];

/* Every filter lives in the address, so a filtered, sorted view is a link
   that can be shared and survives a reload. */
const FILTER_DEFAULTS = {
  q: "",
  arrived_from: "",
  arrived_to: "",
  scope: "alive",
  species_id: "",
  sex: "",
  sort: "",
  dir: "asc" as SortDir,
  page: 1,
};

export function TestSystemListContent() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const scope: Scope = isScope(filters.scope) ? filters.scope : "alive";
  const speciesId = filters.species_id || undefined;
  const sortState = { sort: filters.sort, dir: filters.dir };
  const formatDate = useFormatDate();

  const query = {
    page: filters.page,
    size: PAGE_SIZE,
    q: filters.q || undefined,
    arrived_from: filters.arrived_from || undefined,
    arrived_to: filters.arrived_to || undefined,
    species_id: speciesId,
    sex: (filters.sex || undefined) as Sex | undefined,
    available_only: scope === "available",
    alive_only: scope === "alive" || scope === "due",
    dead_only: scope === "deceased",
    include_archived: scope === "all",
    archived_only: scope === "archived",
    due_within_days: scope === "due" ? DUE_WINDOW_DAYS : undefined,
    sort: sortParam(filters.sort, filters.dir),
  };

  // The previous page's rows stay on screen while a new filter loads, so
  // toggling a filter dims the table rather than tearing it down and
  // rebuilding it (the flicker Nii saw, 2026-10-06).
  const { data, isLoading, isError, isFetching } = useQuery({
    queryKey: queryKeys.testManagement.list(query),
    queryFn: () => getTestSystems(query),
    placeholderData: keepPreviousData,
  });

  /* The species filter, by the name this module uses for each species when
     one is set, else HR's. A select on the list itself: it used to narrow to
     one species only when opened from an Overview card, with a chip saying
     so (Nii, 2026-10-12), and nothing to pick another (Nii, 2026-11-07). */
  const species = useQuery({
    queryKey: queryKeys.hr.species(),
    queryFn: () => getSpeciesList(),
  });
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
  const columns = COLUMNS.filter((column) => !column.scopes || column.scopes.includes(scope));
  const showDeath = columns.some((column) => column.key === "date_of_death");
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });
  const setPage = (page: number) => setFilters({ page });

  return (
    <div className="p-6">
      <PageHeader
        title="Test Systems"
        subtitle={total > 0 ? `${total} on record` : undefined}
        actions={
          <PermissionGate appId="test_management" action="create">
            <Link
              href="/tests/test-systems/new"
              className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:opacity-90"
            >
              <Plus className="size-4" />
              New Test System
            </Link>
          </PermissionGate>
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
            placeholder="ID number, chip ID or PO number"
            aria-label="Search test systems"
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

        <label htmlFor="species-filter" className="sr-only">
          Species
        </label>
        <SearchableSelect
          id="species-filter"
          value={filters.species_id}
          onChange={(value) => setFilters({ species_id: value, page: 1 })}
          options={speciesOptions}
          placeholder="Any species"
          className="w-44"
        />

        <select
          value={filters.sex}
          onChange={(e) => setFilters({ sex: e.target.value, page: 1 })}
          aria-label="Sex"
          className="rounded-lg border border-border bg-background px-2 py-1.5 text-sm"
        >
          <option value="">Any sex</option>
          <option value="male">Male</option>
          <option value="female">Female</option>
        </select>

        {/* By date of arrival: one button that opens a range calendar (user
            feedback, 2026-11-19: the two date boxes crowded the bar). */}
        <DateRangeFilter
          label="Arrived"
          from={filters.arrived_from}
          to={filters.arrived_to}
          onChange={({ from, to }) => setFilters({ arrived_from: from, arrived_to: to, page: 1 })}
          formatDate={formatDate}
          maxToday
        />
      </div>

      {isLoading ? <TableSkeleton /> : null}
      {isError ? <ErrorState message="Could not load the colony." /> : null}

      {data && items.length === 0 ? (
        <EmptyState
          title="Nothing matches"
          detail={
            filters.q ||
            filters.sex ||
            speciesId ||
            filters.arrived_from ||
            filters.arrived_to ||
            scope !== "alive"
              ? "Clear the search and filters to see the whole colony."
              : "No test systems on record yet."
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
                {columns.map((column) => (
                  <th
                    key={column.label}
                    // One line each: the sort control keeps room for its
                    // arrow, which was enough to wrap the headings at 1440px.
                    className="px-3 py-2 font-medium whitespace-nowrap"
                    aria-sort={column.key ? ariaSort(column.key, sortState) : undefined}
                  >
                    {column.key ? (
                      <SortHeader field={column.key} state={sortState} onSort={onSort}>
                        {/* A button resets text-transform, so the row's
                            uppercase stops at the heading without this. */}
                        <span className="uppercase">{column.label}</span>
                      </SortHeader>
                    ) : (
                      column.label
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr
                  key={item.id}
                  // The whole row opens the animal, not just its ID: the
                  // link stays for the keyboard and for a middle click.
                  onClick={(e) => {
                    if ((e.target as HTMLElement).closest("a")) return;
                    router.push(`/tests/test-systems/${item.id}`);
                  }}
                  className="cursor-pointer border-b border-border last:border-0 hover:bg-muted/30"
                >
                  <td className="px-3 py-2 whitespace-nowrap">
                    <TestSystemLink id={item.id} name={item.name} />
                  </td>
                  <td className="px-3 py-2 tabular-nums">
                    {/* Left-aligned with its unit: right-aligned, the weights
                        ran into the date of birth beside them, which the
                        users asked to fix. Blank, not 0.00, for an animal
                        nobody has weighed. */}
                    {formatWeight(item.current_weight_grams, item.weight_unit) || <Blank />}
                  </td>
                  <td className="px-3 py-2">{item.species?.name ?? <Blank />}</td>
                  <td className="px-3 py-2">
                    <DateText value={item.date_of_birth} />
                  </td>
                  <td className="px-3 py-2">{ageLabel(item) || <Blank />}</td>
                  {showDeath ? (
                    <td className="px-3 py-2">
                      <DateText value={item.date_of_death} />
                    </td>
                  ) : null}
                  <td className="px-3 py-2 capitalize">{item.sex ?? <Blank />}</td>
                  <td className="px-3 py-2">
                    <AvailabilityBadge
                      isAvailable={item.is_available}
                      reason={item.unavailable_reason}
                    />
                  </td>
                  <td className="px-3 py-2">
                    {item.next_due_on ? (
                      <span
                        className={cn(
                          "whitespace-nowrap",
                          item.next_due_on < todayISO() ? "font-medium text-destructive" : "text-foreground",
                        )}
                        title={item.next_due_label ?? undefined}
                      >
                        <DateText value={item.next_due_on} />
                        <span className="ml-1 text-xs text-muted-foreground">{item.next_due_label}</span>
                      </span>
                    ) : (
                      <Blank />
                    )}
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
              onClick={() => setPage(Math.max(1, filters.page - 1))}
              disabled={filters.page === 1}
              className="rounded-lg border border-border p-1.5 disabled:opacity-40"
              aria-label="Previous page"
            >
              <ChevronLeft className="size-4" />
            </button>
            <button
              type="button"
              onClick={() => setPage(Math.min(pages, filters.page + 1))}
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
