"use client";

/**
 * Fees → Online payments (`/fees/online-payments`): every payment started
 * online, school fees and application fees alike, newest first. Search
 * (reference, student or application, payer, description), filters
 * (status, kind, "needs attention", dates) and the sorted column live in
 * the URL. "Needs attention" is money taken but not recorded, and credit
 * held to apply or refund.
 *
 * Only failed and abandoned payments can be deleted (they took no money);
 * the checkbox is offered on those rows only.
 */

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Settings2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterCheck,
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { formatMoney } from "@/lib/fees";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import {
  CREDIT_STATE_LABELS,
  OPAY_LIMITS,
  TXN_STATUSES,
  TXN_STATUS_LABELS,
  TXN_STATUS_TONE,
  bulkDeleteOnlinePayments,
  getOnlineSummary,
  listOnlinePayments,
  type TxnListItem,
  type TxnStatus,
} from "@/lib/online-payments";
import { queryKeys } from "@/lib/query-keys";
import type { BulkDeleteResult } from "@/lib/school";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = {
  q: "",
  status: "",
  purpose: "",
  attention: false,
  date_from: "",
  date_to: "",
  student_id: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;
const DELETABLE: TxnStatus[] = ["failed", "abandoned"];

const STATUS_OPTIONS = [
  { value: "", label: "All statuses" },
  ...TXN_STATUSES.map((s) => ({ value: s, label: TXN_STATUS_LABELS[s] })),
];

function ListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("fees");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);

  const { data: summary } = useQuery({
    queryKey: queryKeys.fees.online.summary(),
    queryFn: getOnlineSummary,
  });
  const purposeOptions = useMemo(
    () => [{ value: "", label: "All kinds" }, ...(summary?.purposes ?? [])],
    [summary],
  );

  const params = {
    q: filters.q.trim() || undefined,
    status: (filters.status || undefined) as TxnStatus | undefined,
    purpose: filters.purpose || undefined,
    attention: filters.attention || undefined,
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
    queryKey: queryKeys.fees.online.list(params),
    queryFn: () => listOnlinePayments(params),
    enabled: !rangeBackwards,
  });
  const rows = data?.items ?? [];
  const deletable = rows.filter((r) => DELETABLE.includes(r.status));
  const allOnPageSelected = deletable.length > 0 && deletable.every((r) => selected.has(r.id));

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };
  const onSort = (field: string) => changeFilters({ ...nextSort(sortState, field), page: 1 });
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) deletable.forEach((r) => next.delete(r.id));
      else deletable.forEach((r) => next.add(r.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const bulk = useMutation({
    mutationFn: () => bulkDeleteOnlinePayments([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result);
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.online.all() });
    },
  });

  const filtered = Boolean(
    filters.q || filters.status || filters.purpose || filters.attention || filters.date_from || filters.date_to || filters.student_id,
  );
  const colSpan = perms.canDelete ? 9 : 8;

  return (
    <>
      <ListPage
        title="Online payments"
        crumbs={[{ label: "Fees", href: "/fees" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && perms.canDelete && (
              <GhostButton onClick={() => setConfirmOpen(true)}>Delete ({selected.size})</GhostButton>
            )}
            {perms.has("configure") && (
              <GhostButton onClick={() => router.push("/fees/config/online")}>
                <Settings2 className="size-3.5" aria-hidden="true" />
                Settings
              </GhostButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search payments…"
              title="Search by reference, student or payer"
              aria-label="Search online payments"
              maxLength={OPAY_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <SearchableSelect
              className="sm:w-44"
              value={filters.status}
              onChange={(v) => changeFilters({ status: v, page: 1 })}
              options={STATUS_OPTIONS}
              placeholder="All statuses"
              searchPlaceholder="Search…"
            />
            <SearchableSelect
              className="sm:w-44"
              value={filters.purpose}
              onChange={(v) => changeFilters({ purpose: v, page: 1 })}
              options={purposeOptions}
              placeholder="All kinds"
              searchPlaceholder="Search…"
            />
            <FilterCheck
              label={`Needs attention${summary?.attention ? ` (${summary.attention})` : ""}`}
              checked={filters.attention}
              onChange={(v) => changeFilters({ attention: v, page: 1 })}
            />
            <FilterInput
              type="date"
              aria-label="Started from"
              title="Started from"
              className="sm:w-40"
              value={filters.date_from}
              max={filters.date_to || undefined}
              onChange={(e) => changeFilters({ date_from: e.target.value, page: 1 })}
            />
            <FilterInput
              type="date"
              aria-label="Started to"
              title="Started to"
              className="sm:w-40"
              value={filters.date_to}
              min={filters.date_from || undefined}
              onChange={(e) => changeFilters({ date_to: e.target.value, page: 1 })}
            />
            {filters.student_id && (
              <button
                type="button"
                onClick={() => changeFilters({ student_id: "", page: 1 })}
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
              onPage={(page) => changeFilters({ page })}
              busy={isFetching}
              noun="payments"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {summary && !summary.ready && (
          <div className="border-b border-border bg-muted/40 px-6 py-3 text-sm text-muted-foreground">
            Families can&apos;t pay online at the moment: online payments are off or not fully set up
            {perms.has("configure") ? " (Settings, above)." : "."}
          </div>
        )}
        {summary && summary.attention > 0 && !filters.attention && (
          <button
            type="button"
            onClick={() => changeFilters({ attention: true, page: 1 })}
            className="flex w-full items-center gap-2 border-b border-amber-300/50 bg-amber-50 px-6 py-2.5 text-left text-sm text-amber-900 hover:bg-amber-100 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
          >
            <AlertTriangle className="size-4 shrink-0" aria-hidden="true" />
            {summary.attention} payment{summary.attention === 1 ? " needs" : "s need"} attention: money taken but not
            recorded, or credit to apply or refund. Show them.
          </button>
        )}
        {rangeBackwards && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            The end date is before the start date.
          </div>
        )}
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the online payments.")}
          </div>
        )}
        {deleteResult && (
          <div role="status" className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm">
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} payment{deleteResult.deleted === 1 ? "" : "s"} deleted.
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
          minWidth="min-w-[1100px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    disabled={deletable.length === 0}
                    title={deletable.length === 0 ? "Only failed and abandoned payments can be deleted" : undefined}
                    aria-label="Select all failed and abandoned payments on this page"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="reference" state={sortState} onSort={onSort}>Reference</SortableTh>
              <SortableTh field="created_at" state={sortState} onSort={onSort}>Started</SortableTh>
              <SortableTh field="purpose" state={sortState} onSort={onSort}>Kind</SortableTh>
              <SortableTh field="subject" state={sortState} onSort={onSort}>For</SortableTh>
              <SortableTh field="payer" state={sortState} onSort={onSort}>Payer</SortableTh>
              <SortableTh field="total" state={sortState} onSort={onSort} align="right">Paid</SortableTh>
              <SortableTh field="status" state={sortState} onSort={onSort}>Status</SortableTh>
              <SortableTh field="credit" state={sortState} onSort={onSort}>Recorded as</SortableTh>
            </>
          }
        >
          {rows.map((r) => (
            <PaymentRow
              key={r.id}
              row={r}
              selectable={perms.canDelete}
              selected={selected.has(r.id)}
              onToggle={() => toggleOne(r.id)}
              onOpen={() => router.push(`/fees/online-payments/${r.id}`)}
              formatDateTime={formatDateTime}
            />
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colSpan} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !rangeBackwards
                    ? "Loading online payments…"
                    : filtered
                      ? "No online payments match these filters."
                      : "No online payments yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} payment${selected.size === 1 ? "" : "s"}?`}
        message="Failed and abandoned payments took no money; they are removed for good, with their history. Paid payments are never deleted."
        confirmLabel="Delete permanently"
        destructive
        pending={bulk.isPending}
        error={bulk.error ?? undefined}
        onConfirm={() => bulk.mutate()}
        onCancel={() => {
          bulk.reset();
          setConfirmOpen(false);
        }}
      />
    </>
  );
}

function PaymentRow({
  row,
  selectable,
  selected,
  onToggle,
  onOpen,
  formatDateTime,
}: {
  row: TxnListItem;
  selectable: boolean;
  selected: boolean;
  onToggle: () => void;
  onOpen: () => void;
  formatDateTime: (iso: string) => string;
}) {
  const canDelete = DELETABLE.includes(row.status);
  return (
    <Tr highlight={selected} onClick={onOpen}>
      {selectable && (
        <Td>
          <input
            type="checkbox"
            checked={selected}
            disabled={!canDelete}
            title={canDelete ? undefined : "Only failed and abandoned payments can be deleted: this one took money or may still."}
            onChange={onToggle}
            onClick={(e) => e.stopPropagation()}
            aria-label={`Select payment ${row.reference}`}
            className="size-3.5 cursor-pointer disabled:cursor-not-allowed"
          />
        </Td>
      )}
      <Td className="whitespace-nowrap font-mono text-xs">{row.reference}</Td>
      <Td className="whitespace-nowrap">{formatDateTime(row.created_at)}</Td>
      <Td className="whitespace-nowrap">{row.purpose_label}</Td>
      <Td className="max-w-[16rem]">
        <span className="block truncate font-medium" title={row.subject_label ?? undefined}>
          {row.subject_label ?? "—"}
        </span>
        <span className="block truncate text-xs text-muted-foreground" title={row.description}>
          {row.description}
        </span>
      </Td>
      <Td className="max-w-[14rem]">
        <span className="block truncate" title={row.payer_email}>
          {row.payer_name ?? row.payer_email}
        </span>
        {row.payer_name && <span className="block truncate text-xs text-muted-foreground">{row.payer_email}</span>}
      </Td>
      <Td align="right" className="whitespace-nowrap tabular-nums">
        {formatMoney(row.total, row.currency)}
        {row.charge > 0 && (
          <span className="block text-xs text-muted-foreground">incl. {formatMoney(row.charge, row.currency)} charge</span>
        )}
      </Td>
      <Td>
        <StatusPill tone={TXN_STATUS_TONE[row.status]}>{TXN_STATUS_LABELS[row.status]}</StatusPill>
      </Td>
      <Td className="max-w-[12rem]">
        {row.result_label && <span className="block truncate font-mono text-xs">{row.result_label}</span>}
        {row.credit_state && (
          <span className="block text-xs">
            <StatusPill tone={row.credit_state === "open" ? "warn" : "neutral"}>
              {CREDIT_STATE_LABELS[row.credit_state]}
            </StatusPill>{" "}
            {row.credit_state === "open" && formatMoney(row.credit_amount, row.currency)}
          </span>
        )}
        {!row.result_label && !row.credit_state && <span className="text-muted-foreground">—</span>}
      </Td>
    </Tr>
  );
}

export function OnlinePaymentList() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <ListInner />
    </PermissionGate>
  );
}
