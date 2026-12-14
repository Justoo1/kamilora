"use client";

/**
 * Bills: every student's term and extra bills, each an accounting invoice to
 * the primary guardian.
 *
 * Search (bill number, student, guardian), filters (state, kind, term,
 * class) and the sorted column live in the URL, so a filtered list can be
 * shared. Only draft bills can be deleted (a posted one is cancelled from
 * its page); the server says which of a selection it refused and why.
 */

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  BILL_KIND_LABELS,
  BILL_STATE_FILTERS,
  FEE_LIMITS,
  bulkDeleteBills,
  formatMoney,
  listBills,
  type BillKind,
  type BillListItem,
  type BillStateFilter,
  type BulkDeleteResult,
} from "@/lib/fees";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, fetchClassOptions, termOptions } from "@/lib/school";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

import { BillStatePill } from "./FeesShared";

const FILTER_DEFAULTS = {
  q: "",
  state: "",
  kind: "",
  term_id: "",
  class_id: "",
  student_id: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

const STATE_OPTIONS = [{ value: "", label: "All states" }, ...BILL_STATE_FILTERS];
const KIND_OPTIONS = [
  { value: "", label: "Term and extra bills" },
  { value: "term", label: BILL_KIND_LABELS.term },
  { value: "extra", label: BILL_KIND_LABELS.extra },
];

function BillListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("fees");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const termOpts = useMemo(
    () => [{ value: "", label: "All terms" }, ...termOptions(years ?? [])],
    [years],
  );
  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ limit: 200 }),
    queryFn: () => fetchClassOptions({ limit: 200 }),
  });
  const classOptions = useMemo(
    () => [
      { value: "", label: "All classes" },
      ...(classes ?? []).map((c) => ({ value: c.id, label: `${c.name} · ${c.academic_year}` })),
    ],
    [classes],
  );

  const params = {
    q: filters.q.trim() || undefined,
    state: (filters.state || undefined) as BillStateFilter | undefined,
    kind: (filters.kind || undefined) as BillKind | undefined,
    term_id: filters.term_id || undefined,
    class_id: filters.class_id || undefined,
    student_id: filters.student_id || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.fees.bills.list(params),
    queryFn: () => listBills(params),
  });
  const rows = data?.items ?? [];
  const drafts = rows.filter((r) => r.state === "draft");
  const allOnPageSelected = drafts.length > 0 && drafts.every((r) => selected.has(r.id));

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };
  const onSort = (field: string) => changeFilters({ ...nextSort(sortState, field), page: 1 });

  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) drafts.forEach((r) => next.delete(r.id));
      else drafts.forEach((r) => next.add(r.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteBills([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result);
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.all() });
    },
  });

  const filtered = Boolean(
    filters.q || filters.state || filters.kind || filters.term_id || filters.class_id || filters.student_id,
  );
  const colSpan = perms.canDelete ? 12 : 11;

  return (
    <>
      <ListPage
        title="Bills"
        crumbs={[{ label: "Fees", href: "/fees" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && perms.canDelete && (
              <GhostButton onClick={() => setConfirmOpen(true)}>Delete ({selected.size})</GhostButton>
            )}
            {perms.has("bill") && (
              <GhostButton onClick={() => router.push("/fees/billing")}>Bill a term</GhostButton>
            )}
            {perms.canCreate && (
              <PrimaryButton
                onClick={() =>
                  router.push(
                    filters.student_id ? `/fees/bills/new?student_id=${filters.student_id}` : "/fees/bills/new",
                  )
                }
              >
                <Plus className="size-3.5" aria-hidden="true" />
                Extra bill
              </PrimaryButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search bill, student, guardian…"
              aria-label="Search bills"
              maxLength={FEE_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <SearchableSelect
              className="sm:w-40"
              value={filters.state}
              onChange={(v) => changeFilters({ state: v, page: 1 })}
              options={STATE_OPTIONS}
              placeholder="All states"
              searchPlaceholder="Search…"
            />
            <SearchableSelect
              className="sm:w-48"
              value={filters.kind}
              onChange={(v) => changeFilters({ kind: v, page: 1 })}
              options={KIND_OPTIONS}
              placeholder="Term and extra bills"
              searchPlaceholder="Search…"
            />
            <SearchableSelect
              className="sm:w-56"
              value={filters.term_id}
              onChange={(v) => changeFilters({ term_id: v, page: 1 })}
              options={termOpts}
              placeholder="All terms"
              searchPlaceholder="Search terms…"
            />
            <SearchableSelect
              className="sm:w-56"
              value={filters.class_id}
              onChange={(v) => changeFilters({ class_id: v, page: 1 })}
              options={classOptions}
              placeholder="All classes"
              searchPlaceholder="Search classes…"
            />
            {filters.student_id && (
              <GhostButton onClick={() => changeFilters({ student_id: "", page: 1 })}>
                One student only: show all
              </GhostButton>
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
              noun="bills"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the bills.")}
          </div>
        )}
        {deleteResult && (
          <div role="status" className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm">
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} draft bill{deleteResult.deleted === 1 ? "" : "s"} deleted.
                {deleteResult.failed.length > 0 && ` ${deleteResult.failed.length} could not be deleted:`}
              </p>
              {deleteResult.failed.length > 0 && (
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
                  {deleteResult.failed.map((f) => (
                    <li key={f.id}>
                      <span className="font-medium text-foreground">{f.label}</span>: {f.reason}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <button
              type="button"
              onClick={() => setDeleteResult(null)}
              className="shrink-0 text-xs text-muted-foreground hover:text-foreground"
            >
              Dismiss
            </button>
          </div>
        )}

        <ListTable
          minWidth="min-w-[1200px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    disabled={drafts.length === 0}
                    title={drafts.length === 0 ? "Only draft bills can be deleted" : undefined}
                    aria-label="Select all draft bills on this page"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="number" state={sortState} onSort={onSort}>Bill</SortableTh>
              <SortableTh field="date" state={sortState} onSort={onSort}>Date</SortableTh>
              <SortableTh field="due_date" state={sortState} onSort={onSort}>Due</SortableTh>
              <SortableTh field="student" state={sortState} onSort={onSort}>Student</SortableTh>
              <SortableTh field="class" state={sortState} onSort={onSort}>Class</SortableTh>
              <SortableTh field="term" state={sortState} onSort={onSort}>Term</SortableTh>
              <SortableTh field="guardian" state={sortState} onSort={onSort}>Billed to</SortableTh>
              <SortableTh field="total" state={sortState} onSort={onSort} align="right">Total</SortableTh>
              <SortableTh field="balance" state={sortState} onSort={onSort} align="right">Balance</SortableTh>
              <SortableTh field="state" state={sortState} onSort={onSort}>State</SortableTh>
              <SortableTh field="kind" state={sortState} onSort={onSort}>Kind</SortableTh>
            </>
          }
        >
          {rows.map((r) => (
            <BillRow
              key={r.id}
              row={r}
              selectable={perms.canDelete}
              selected={selected.has(r.id)}
              onToggle={() => toggleOne(r.id)}
              onOpen={() => router.push(`/fees/bills/${r.id}`)}
              formatDate={formatDate}
            />
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colSpan} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading bills…"
                    : filtered
                      ? "No bills match these filters."
                      : "No bills yet. Bill a term, or raise an extra bill for a student."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} draft bill${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            The draft {selected.size === 1 ? "bill and its draft invoice are" : "bills and their draft invoices are"}{" "}
            removed for good. The students can be billed again. Posted bills are never deleted: cancel them
            from the bill&apos;s page.
          </>
        }
        confirmLabel="Delete permanently"
        destructive
        pending={bulkMutation.isPending}
        error={bulkMutation.error ?? undefined}
        onConfirm={() => bulkMutation.mutate()}
        onCancel={() => {
          bulkMutation.reset();
          setConfirmOpen(false);
        }}
      />
    </>
  );
}

function BillRow({
  row,
  selectable,
  selected,
  onToggle,
  onOpen,
  formatDate,
}: {
  row: BillListItem;
  selectable: boolean;
  selected: boolean;
  onToggle: () => void;
  onOpen: () => void;
  formatDate: (iso: string) => string;
}) {
  const draft = row.state === "draft";
  return (
    <Tr highlight={selected} onClick={onOpen}>
      {selectable && (
        <Td>
          <input
            type="checkbox"
            checked={selected}
            disabled={!draft}
            title={draft ? undefined : "Only draft bills can be deleted. Cancel a posted bill from its page."}
            onChange={onToggle}
            onClick={(e) => e.stopPropagation()}
            aria-label={`Select the bill of ${row.student.full_name}`}
            className="size-3.5 cursor-pointer disabled:cursor-not-allowed"
          />
        </Td>
      )}
      <Td className="whitespace-nowrap font-mono text-xs">{row.number}</Td>
      <Td className="whitespace-nowrap">{formatDate(row.date)}</Td>
      <Td className="whitespace-nowrap">
        {row.due_date ? formatDate(row.due_date) : <span className="text-muted-foreground">—</span>}{" "}
        {row.overdue && <OverdueBadge due={row.due_date} open />}
      </Td>
      <Td className="max-w-[14rem]">
        <span className="block truncate font-medium" title={row.student.full_name}>
          {row.student.full_name}
        </span>
        <span className="text-xs text-muted-foreground">{row.student.student_number}</span>
      </Td>
      <Td className="max-w-[10rem] truncate" title={row.school_class?.name}>
        {row.school_class?.name ?? <span className="text-muted-foreground">—</span>}
      </Td>
      <Td className="max-w-[12rem] truncate" title={row.term ? `${row.term.name} · ${row.academic_year?.name ?? ""}` : undefined}>
        {row.term ? (
          <>
            {row.term.name}
            {row.academic_year && <span className="text-muted-foreground"> · {row.academic_year.name}</span>}
          </>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </Td>
      <Td className="max-w-[12rem] truncate" title={row.guardian.name}>
        {row.guardian.name}
      </Td>
      <Td align="right" className="whitespace-nowrap tabular-nums">{formatMoney(row.total, row.currency)}</Td>
      <Td align="right" className="whitespace-nowrap tabular-nums">
        {row.state === "draft" || row.state === "cancelled" ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          formatMoney(row.balance, row.currency)
        )}
      </Td>
      <Td>
        <BillStatePill state={row.state} />
      </Td>
      <Td className="whitespace-nowrap text-[13px] text-muted-foreground">{BILL_KIND_LABELS[row.kind]}</Td>
    </Tr>
  );
}

export function BillListContent() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <BillListInner />
    </PermissionGate>
  );
}
