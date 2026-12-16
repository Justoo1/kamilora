"use client";

/**
 * Pay runs: one row per month, draft → posted → paid, or cancelled.
 *
 * Search (month name or notes), filters (state, year) and the sorted column
 * live in the URL. "New pay run" picks a month and a pay date. Draft and
 * cancelled runs can be deleted; the server says which of a selection it
 * refused and why.
 */

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  ErpInput,
  ErpTextarea,
  Field,
  FilterInput,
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
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import {
  PAYROLL_APP,
  PAY_LIMITS,
  RUN_STATE_LABELS,
  RUN_STATE_TONE,
  bulkDeleteRuns,
  createRun,
  formatMoney,
  fromMonthInput,
  lastDayOfMonth,
  listRuns,
  runActions,
  type BulkDeleteResult,
  type RunListItem,
  type RunState,
} from "@/lib/payroll";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = {
  q: "",
  state: "",
  year: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

const STATE_OPTIONS = [
  { value: "", label: "All states" },
  ...(["draft", "posted", "paid", "cancelled"] as RunState[]).map((s) => ({ value: s, label: RUN_STATE_LABELS[s] })),
];

function RunListInner() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();
  const perms = useAppPermissions(PAYROLL_APP);

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);
  const [newOpen, setNewOpen] = useState(false);

  const thisYear = new Date().getFullYear();
  const yearOptions = useMemo(
    () => [
      { value: "", label: "All years" },
      ...Array.from({ length: 8 }, (_, i) => String(thisYear + 1 - i)).map((y) => ({ value: y, label: y })),
    ],
    [thisYear],
  );

  const params = {
    q: filters.q.trim() || undefined,
    state: (filters.state || undefined) as RunState | undefined,
    year: filters.year ? Number(filters.year) : undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.payroll.runs.list(params),
    queryFn: () => listRuns(params),
  });
  const rows = data?.items ?? [];
  const deletable = rows.filter((r) => runActions(r.state).remove);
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

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteRuns([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result);
      queryClient.invalidateQueries({ queryKey: queryKeys.payroll.runs.all() });
    },
  });

  const filtered = Boolean(filters.q) || Boolean(filters.state) || Boolean(filters.year);
  const colSpan = perms.canDelete ? 8 : 7;

  return (
    <>
      <ListPage
        title="Pay runs"
        crumbs={[{ label: "Employees", href: "/hr" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && perms.canDelete && (
              <GhostButton onClick={() => setConfirmOpen(true)}>Delete ({selected.size})</GhostButton>
            )}
            {perms.canCreate && (
              <PrimaryButton onClick={() => setNewOpen(true)}>
                <Plus className="size-3.5" aria-hidden="true" />
                New pay run
              </PrimaryButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search month or notes…"
              aria-label="Search pay runs by month or notes"
              maxLength={PAY_LIMITS.search}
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
              className="sm:w-36"
              value={filters.year}
              onChange={(v) => changeFilters({ year: v, page: 1 })}
              options={yearOptions}
              placeholder="All years"
              searchPlaceholder="Search years…"
            />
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
              noun="pay runs"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the pay runs.")}
          </div>
        )}
        {deleteResult && (
          <div role="status" className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm">
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} pay run{deleteResult.deleted === 1 ? "" : "s"} deleted.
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
          minWidth="min-w-[860px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    disabled={deletable.length === 0}
                    title={deletable.length === 0 ? "Only draft and cancelled runs can be deleted" : undefined}
                    aria-label="Select all deletable pay runs on this page"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="period" state={sortState} onSort={onSort}>
                Month
              </SortableTh>
              <SortableTh field="pay_date" state={sortState} onSort={onSort}>
                Pay date
              </SortableTh>
              <SortableTh field="state" state={sortState} onSort={onSort}>
                State
              </SortableTh>
              <SortableTh field="employees" state={sortState} onSort={onSort} align="right">
                Employees
              </SortableTh>
              <SortableTh field="gross" state={sortState} onSort={onSort} align="right">
                Gross pay
              </SortableTh>
              <SortableTh field="net" state={sortState} onSort={onSort} align="right">
                Net pay
              </SortableTh>
              <SortableTh field="paid_on" state={sortState} onSort={onSort}>
                Paid on
              </SortableTh>
            </>
          }
        >
          {rows.map((r) => (
            <RunRow
              key={r.id}
              row={r}
              selectable={perms.canDelete}
              selected={selected.has(r.id)}
              onToggle={() => toggleOne(r.id)}
              onOpen={() => router.push(`/payroll/runs/${r.id}`)}
              formatDate={formatDate}
            />
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colSpan} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading pay runs…"
                    : filtered
                      ? "No pay runs match these filters."
                      : "No pay runs yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} pay run${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            {selected.size === 1 ? "This run and its payslips are" : "These runs and their payslips are"} removed for
            good. Posted and paid runs are never deleted.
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
      {newOpen && (
        <NewRunDialog
          onClose={() => setNewOpen(false)}
          onCreated={(id) => {
            queryClient.invalidateQueries({ queryKey: queryKeys.payroll.runs.all() });
            toast("Pay run created");
            router.push(`/payroll/runs/${id}`);
          }}
        />
      )}
    </>
  );
}

function RunRow({
  row,
  selectable,
  selected,
  onToggle,
  onOpen,
  formatDate,
}: {
  row: RunListItem;
  selectable: boolean;
  selected: boolean;
  onToggle: () => void;
  onOpen: () => void;
  formatDate: (iso: string) => string;
}) {
  const deletable = runActions(row.state).remove;
  return (
    <Tr highlight={selected} onClick={onOpen}>
      {selectable && (
        <Td>
          <input
            type="checkbox"
            checked={selected}
            disabled={!deletable}
            title={deletable ? undefined : "Posted and paid runs can't be deleted. Reopen it first."}
            onChange={onToggle}
            onClick={(e) => e.stopPropagation()}
            aria-label={`Select ${row.title}`}
            className="size-3.5 cursor-pointer disabled:cursor-not-allowed"
          />
        </Td>
      )}
      <Td className="whitespace-nowrap font-medium">{row.title.replace(/^Payroll /, "")}</Td>
      <Td className="whitespace-nowrap">{formatDate(row.pay_date)}</Td>
      <Td>
        <StatusPill tone={RUN_STATE_TONE[row.state]}>{RUN_STATE_LABELS[row.state]}</StatusPill>
      </Td>
      <Td align="right" className="tabular-nums">
        {row.employees}
      </Td>
      <Td align="right" className="tabular-nums">
        {formatMoney(row.gross, row.currency)}
      </Td>
      <Td align="right" className="tabular-nums font-medium">
        {formatMoney(row.net, row.currency)}
      </Td>
      <Td className="whitespace-nowrap">
        {row.paid_on ? formatDate(row.paid_on) : <span className="text-muted-foreground">—</span>}
      </Td>
    </Tr>
  );
}

/** A month and its pay date (the month's last day to start with). */
function NewRunDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (id: string) => void }) {
  const now = new Date();
  const initialMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const [month, setMonth] = useState(initialMonth);
  const [payDate, setPayDate] = useState(lastDayOfMonth(initialMonth));
  const [notes, setNotes] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});

  const mutation = useMutation({
    mutationFn: () =>
      createRun({ period: fromMonthInput(month) as string, pay_date: payDate, notes: notes.trim() || null }),
    onSuccess: (run) => onCreated(run.id),
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const submit = () => {
    const next: FieldErrors = {};
    const period = fromMonthInput(month);
    if (!period) next.period = "Month is required.";
    if (!payDate) next.pay_date = "Pay date is required.";
    else if (period && payDate < period) next.pay_date = "Pay date must be on or after the first day of the month paid.";
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  };

  const banner = mutation.error ? formErrorFrom(mutation.error, "Couldn't create the pay run.") : null;

  return (
    <Modal open onClose={onClose} title="New pay run" maxWidth="max-w-lg">
      <div className="space-y-4">
        {banner && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        <Field label="Month paid" required>
          <ErpInput
            type="month"
            value={month}
            onChange={(e) => {
              const value = e.target.value;
              setMonth(value);
              if (/^\d{4}-\d{2}$/.test(value)) setPayDate(lastDayOfMonth(value));
              setErrors((p) => clearField(clearField(p, "period"), "pay_date"));
            }}
          />
          {errors.period && <p className="text-xs text-destructive">{errors.period}</p>}
        </Field>
        <Field label="Pay date" required help="The day salaries are paid. The posting is dated in the month paid.">
          <ErpInput
            type="date"
            value={payDate}
            onChange={(e) => {
              setPayDate(e.target.value);
              setErrors((p) => clearField(p, "pay_date"));
            }}
          />
          {errors.pay_date && <p className="text-xs text-destructive">{errors.pay_date}</p>}
        </Field>
        <Field label="Notes">
          <ErpTextarea
            rows={2}
            maxLength={PAY_LIMITS.notes}
            value={notes}
            onChange={(e) => {
              setNotes(e.target.value);
              setErrors((p) => clearField(p, "notes"));
            }}
          />
          {errors.notes && <p className="text-xs text-destructive">{errors.notes}</p>}
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Creating…" : "Create"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

export function RunListContent() {
  return (
    <PermissionGate appId={PAYROLL_APP} action="read" fallback={<AccessDenied />}>
      <RunListInner />
    </PermissionGate>
  );
}
