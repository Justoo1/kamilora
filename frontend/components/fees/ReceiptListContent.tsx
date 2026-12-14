"use client";

/**
 * Receipts: one per payment recorded against a student, spread over their
 * bills. Search (receipt number, student, payer, reference), filters
 * (journal, status, date range) and the sorted column live in the URL.
 * Receipts are never deleted: a wrong one is voided from its page.
 */

import { useMemo } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterInput,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  FEE_LIMITS,
  RECEIPT_STATUS_LABELS,
  fetchJournalOptions,
  formatMoney,
  listReceipts,
  type ReceiptStatus,
} from "@/lib/fees";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = {
  q: "",
  journal_id: "",
  status: "",
  date_from: "",
  date_to: "",
  student_id: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

const STATUS_OPTIONS = [
  { value: "", label: "Posted and void" },
  { value: "posted", label: RECEIPT_STATUS_LABELS.posted },
  { value: "void", label: RECEIPT_STATUS_LABELS.void },
];

function ReceiptListInner() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("fees");

  const { data: journals } = useQuery({
    queryKey: queryKeys.fees.journalOptions("payment"),
    queryFn: () => fetchJournalOptions("payment"),
  });
  const journalOptions = useMemo(
    () => [{ value: "", label: "All journals" }, ...(journals ?? []).map((j) => ({ value: j.id, label: j.name }))],
    [journals],
  );

  const params = {
    q: filters.q.trim() || undefined,
    journal_id: filters.journal_id || undefined,
    status: (filters.status || undefined) as ReceiptStatus | undefined,
    date_from: filters.date_from || undefined,
    date_to: filters.date_to || undefined,
    student_id: filters.student_id || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };
  const rangeBackwards = Boolean(filters.date_from && filters.date_to && filters.date_to < filters.date_from);

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.fees.receipts.list(params),
    queryFn: () => listReceipts(params),
    enabled: !rangeBackwards,
  });
  const rows = data?.items ?? [];
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });
  const filtered = Boolean(
    filters.q || filters.journal_id || filters.status || filters.date_from || filters.date_to || filters.student_id,
  );

  return (
    <ListPage
      title="Receipts"
      crumbs={[{ label: "Fees", href: "/fees" }]}
      actions={
        perms.canCreate ? (
          <PrimaryButton
            onClick={() =>
              router.push(
                filters.student_id ? `/fees/payments/new?student_id=${filters.student_id}` : "/fees/payments/new",
              )
            }
          >
            <Plus className="size-3.5" aria-hidden="true" />
            Record payment
          </PrimaryButton>
        ) : undefined
      }
      filters={
        <>
          <FilterInput
            type="search"
            placeholder="Search receipt, student, payer…"
            aria-label="Search receipts"
            maxLength={FEE_LIMITS.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
          />
          <SearchableSelect
            className="sm:w-48"
            value={filters.journal_id}
            onChange={(v) => setFilters({ journal_id: v, page: 1 })}
            options={journalOptions}
            placeholder="All journals"
            searchPlaceholder="Search journals…"
          />
          <SearchableSelect
            className="sm:w-40"
            value={filters.status}
            onChange={(v) => setFilters({ status: v, page: 1 })}
            options={STATUS_OPTIONS}
            placeholder="Posted and void"
            searchPlaceholder="Search…"
          />
          <FilterInput
            type="date"
            aria-label="From date"
            title="From date"
            className="sm:w-40"
            value={filters.date_from}
            max={filters.date_to || undefined}
            onChange={(e) => setFilters({ date_from: e.target.value, page: 1 })}
          />
          <FilterInput
            type="date"
            aria-label="To date"
            title="To date"
            className="sm:w-40"
            value={filters.date_to}
            min={filters.date_from || undefined}
            onChange={(e) => setFilters({ date_to: e.target.value, page: 1 })}
          />
          {filters.student_id && (
            <button
              type="button"
              onClick={() => setFilters({ student_id: "", page: 1 })}
              className="h-8 rounded-md bg-muted px-3 text-[13px] hover:bg-muted/70"
            >
              One student only: show all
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
            onPage={(page) => setFilters({ page })}
            busy={isFetching}
            noun="receipts"
          />
        ) : undefined
      }
      scrollKey={filters.page}
    >
      {rangeBackwards && (
        <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          The end date is before the start date.
        </div>
      )}
      {error && (
        <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the receipts.")}
        </div>
      )}
      <ListTable
        minWidth="min-w-[1000px]"
        head={
          <>
            <SortableTh field="number" state={sortState} onSort={onSort}>Receipt</SortableTh>
            <SortableTh field="date" state={sortState} onSort={onSort}>Date</SortableTh>
            <SortableTh field="student" state={sortState} onSort={onSort}>Student</SortableTh>
            <SortableTh field="journal" state={sortState} onSort={onSort}>Paid into</SortableTh>
            <SortableTh field="payer" state={sortState} onSort={onSort}>Paid by</SortableTh>
            <SortableTh field="amount" state={sortState} onSort={onSort} align="right">Amount</SortableTh>
            <SortableTh field="status" state={sortState} onSort={onSort}>Status</SortableTh>
          </>
        }
      >
        {rows.map((r) => (
          <Tr key={r.id} onClick={() => router.push(`/fees/receipts/${r.id}`)}>
            <Td className="whitespace-nowrap font-mono text-xs">{r.number}</Td>
            <Td className="whitespace-nowrap">{formatDate(r.date)}</Td>
            <Td className="max-w-[14rem]">
              <span className="block truncate font-medium" title={r.student.full_name}>
                {r.student.full_name}
              </span>
              <span className="text-xs text-muted-foreground">{r.student.student_number}</span>
            </Td>
            <Td className="max-w-[10rem] truncate" title={r.journal.name}>
              {r.journal.name}
            </Td>
            <Td className="max-w-[12rem] truncate" title={r.payer_name ?? undefined}>
              {r.payer_name ?? <span className="text-muted-foreground">—</span>}
              {r.reference && <span className="block text-xs text-muted-foreground">{r.reference}</span>}
            </Td>
            <Td align="right" className={r.status === "void" ? "tabular-nums text-muted-foreground line-through" : "tabular-nums"}>
              {formatMoney(r.amount, r.currency)}
            </Td>
            <Td>
              <StatusPill tone={r.status === "posted" ? "good" : "neutral"}>{RECEIPT_STATUS_LABELS[r.status]}</StatusPill>
            </Td>
          </Tr>
        ))}
        {rows.length === 0 && (
          <Tr>
            <Td colSpan={7} align="center">
              <span className="text-muted-foreground">
                {data === undefined && !rangeBackwards
                  ? "Loading receipts…"
                  : filtered
                    ? "No receipts match these filters."
                    : "No receipts yet."}
              </span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </ListPage>
  );
}

export function ReceiptListContent() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <ReceiptListInner />
    </PermissionGate>
  );
}
