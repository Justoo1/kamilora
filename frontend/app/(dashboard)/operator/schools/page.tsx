"use client";

/**
 * Operator console → Schools: every school on this server with its plan,
 * state, counts and the date it is covered until. Search, filters, sort and
 * page live in the URL; the list is paged and sorted on the server.
 *
 * No bulk delete here on purpose: a school's data is deleted one school at a
 * time, after it has been closed for the waiting period, typing its name
 * (Phase 15 design, agreed 2026-12-20).
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import {
  FilterInput,
  FilterSelect,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  PLAN_LIMITS,
  STATE_LABELS,
  STATE_TONES,
  listPlans,
  listSchools,
  type AccountState,
} from "@/lib/tenants";
import { useUrlFilters } from "@/lib/use-url-filters";

const PAGE_SIZE = 25;
const FILTER_DEFAULTS = { q: "", state: "", plan: "", page: 1, sort: "", dir: "asc" as SortDir };
const CRUMBS = [{ label: "Operator", href: "/operator/schools" }];

export default function OperatorSchoolsPage() {
  const { formatDate, formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);

  const params = {
    q: filters.q.trim() || undefined,
    state: (filters.state || undefined) as AccountState | undefined,
    plan_id: filters.plan || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.tenants.schools.list(params),
    queryFn: () => listSchools(params),
    placeholderData: (prev) => prev,
  });
  const { data: plans } = useQuery({
    queryKey: queryKeys.tenants.plans.list({ size: 100 }),
    queryFn: () => listPlans({ size: 100 }),
  });
  const rows = data?.items ?? [];

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => setFilters({ page: 1, ...patch });
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));
  const filtered = Boolean(filters.q.trim() || filters.state || filters.plan);

  return (
    <ListPage
      title="Schools"
      crumbs={CRUMBS}
      scrollKey={filters.page}
      actions={
        <Link
          href="/operator/schools/new"
          className="flex h-8 items-center gap-1.5 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90"
        >
          New school
        </Link>
      }
      filters={
        <>
          <FilterInput
            type="search"
            placeholder="Search school or plan…"
            aria-label="Search schools"
            className="sm:w-64"
            maxLength={PLAN_LIMITS.search}
            value={filters.q}
            onChange={(e) => changeFilters({ q: e.target.value })}
          />
          <FilterSelect
            aria-label="State"
            value={filters.state}
            onChange={(e) => changeFilters({ state: e.target.value })}
          >
            <option value="">Every state</option>
            {(Object.keys(STATE_LABELS) as AccountState[]).map((s) => (
              <option key={s} value={s}>
                {STATE_LABELS[s]}
              </option>
            ))}
          </FilterSelect>
          <SearchableSelect
            className="sm:w-48"
            placeholder="Every plan"
            value={filters.plan}
            onChange={(value) => changeFilters({ plan: value })}
            options={[
              { value: "", label: "Every plan" },
              ...(plans?.items ?? []).map((p) => ({ value: p.id, label: p.name })),
            ]}
          />
        </>
      }
      footer={
        <Pager
          page={filters.page}
          pages={data?.pages ?? 1}
          size={PAGE_SIZE}
          total={data?.total ?? 0}
          busy={isFetching}
          noun={filtered ? "matching schools" : "schools"}
          onPage={(page) => setFilters({ page })}
        />
      }
    >
      {error && (
        <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the schools.")}
        </div>
      )}
      <ListTable
        minWidth="min-w-[960px]"
        head={
          <>
            <SortableTh field="school_name" state={sortState} onSort={onSort}>School</SortableTh>
            <SortableTh field="plan" state={sortState} onSort={onSort}>Plan</SortableTh>
            <SortableTh field="state" state={sortState} onSort={onSort}>State</SortableTh>
            <SortableTh field="covered_until" state={sortState} onSort={onSort}>Covered until</SortableTh>
            <SortableTh field="last_active_at" state={sortState} onSort={onSort}>Last sign-in</SortableTh>
            <SortableTh field="created_at" state={sortState} onSort={onSort}>Since</SortableTh>
            <Th align="right">Students</Th>
            <Th align="right">Staff</Th>
            <Th align="right">Files (MB)</Th>
          </>
        }
      >
        {rows.map((s) => (
          <Tr key={s.id}>
            <Td className="max-w-[16rem]">
              <Link
                href={`/operator/schools/${s.id}`}
                className="block truncate font-medium text-foreground hover:text-primary hover:underline"
                title={s.school_name}
              >
                {s.school_name}
              </Link>
            </Td>
            <Td className="max-w-[12rem] truncate" title={s.plan?.name}>
              {s.plan?.name ?? <span className="text-muted-foreground">No plan</span>}
            </Td>
            <Td>
              <span className="inline-flex items-center gap-1">
                <StatusPill tone={STATE_TONES[s.state]}>{s.state_label}</StatusPill>
                {s.held && <StatusPill tone="neutral">Held</StatusPill>}
              </span>
            </Td>
            <Td className="whitespace-nowrap">{s.covered_until ? formatDate(s.covered_until) : "—"}</Td>
            <Td className="whitespace-nowrap">{s.last_active_at ? formatDateTime(s.last_active_at) : "Never"}</Td>
            <Td className="whitespace-nowrap">{s.created_at ? formatDate(s.created_at) : ""}</Td>
            <Td align="right">{s.students}</Td>
            <Td align="right">{s.staff}</Td>
            <Td align="right">{s.storage_mb}</Td>
          </Tr>
        ))}
        {rows.length === 0 && (
          <Tr>
            <Td colSpan={9} align="center">
              <span className="text-muted-foreground">
                {data === undefined && !error
                  ? "Loading schools…"
                  : filtered
                    ? "No school matches these filters."
                    : "No schools yet."}
              </span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </ListPage>
  );
}
