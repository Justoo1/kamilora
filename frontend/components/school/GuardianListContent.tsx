"use client";

/**
 * Guardians: every contact linked to at least one student, with the students
 * they are linked to.
 *
 * No bulk delete here, unlike other list pages. A guardian is a Contacts
 * record, not a school record: the same contact may be a customer, a vendor
 * or an employee's emergency contact, so deleting it from the school would
 * reach well beyond the school. A guardian is unlinked on the student's page,
 * and the contact itself is managed in Contacts.
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { FilterInput, ListPage, ListTable, Pager, SortableTh, Td, Th, Tr } from "@/components/erp";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import { MAX_LEN, fetchGuardians } from "@/lib/school";

const FILTER_DEFAULTS = {
  q: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

function GuardianListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);

  const params = {
    q: filters.q.trim() || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.school.guardians.list(params),
    queryFn: () => fetchGuardians(params),
  });
  const rows = data?.items ?? [];

  return (
    <ListPage
      title="Guardians"
      crumbs={[{ label: "School", href: "/school" }]}
      filters={
        <>
          <FilterInput
            type="search"
            placeholder="Search name, phone, email…"
            aria-label="Search guardians"
            maxLength={MAX_LEN.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
          />
          <p className="text-xs text-muted-foreground">
            Guardians are Contacts records, so they are edited and deleted in Contacts. To unlink
            one from a student, open the student.
          </p>
        </>
      }
      footer={
        data ? (
          <Pager
            page={data.page}
            pages={data.pages}
            size={data.size}
            total={data.total}
            onPage={(page) => setFilters({ page })}
            busy={isFetching}
            noun="guardians"
          />
        ) : undefined
      }
      scrollKey={filters.page}
    >
      {error && (
        <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          {error instanceof Error ? error.message : "Couldn't load the guardians."}
        </div>
      )}

      <ListTable
        minWidth="min-w-[900px]"
        head={
          <>
            <SortableTh field="name" state={sortState} onSort={onSort}>
              Name
            </SortableTh>
            <SortableTh field="phone" state={sortState} onSort={onSort}>
              Phone
            </SortableTh>
            <SortableTh field="email" state={sortState} onSort={onSort}>
              Email
            </SortableTh>
            <Th>Students</Th>
          </>
        }
      >
        {rows.map((g) => (
          <Tr key={g.partner_id}>
            <Td className="max-w-[16rem] truncate" title={g.name}>
              <Link
                href={`/partners/${g.partner_id}`}
                className="font-medium text-foreground underline-offset-2 hover:underline"
              >
                {g.name}
              </Link>
            </Td>
            <Td className="whitespace-nowrap">
              {[g.mobile, g.phone].filter(Boolean).join(" · ") || (
                <span className="text-muted-foreground">—</span>
              )}
            </Td>
            <Td className="max-w-[16rem] truncate" title={g.email ?? undefined}>
              {g.email ? (
                <a href={`mailto:${g.email}`} className="underline-offset-2 hover:underline">
                  {g.email}
                </a>
              ) : (
                <span className="text-muted-foreground">—</span>
              )}
            </Td>
            <Td>
              <span className="flex flex-wrap gap-x-3 gap-y-0.5">
                {g.students.map((s) => (
                  <Link
                    key={s.id}
                    href={`/school/students/${s.id}`}
                    className="text-primary underline-offset-2 hover:underline"
                  >
                    {s.name}
                  </Link>
                ))}
              </span>
            </Td>
          </Tr>
        ))}
        {rows.length === 0 && (
          <Tr>
            <Td colSpan={4} align="center">
              <span className="text-muted-foreground">
                {data === undefined
                  ? "Loading guardians…"
                  : filters.q
                    ? "No guardians match this search."
                    : "No guardians yet. Add one from a student's page."}
              </span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </ListPage>
  );
}

export function GuardianListContent() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <GuardianListInner />
    </PermissionGate>
  );
}
