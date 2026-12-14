"use client";

/**
 * Pay profiles: one per employee on (or once on) the payroll.
 *
 * Search (name, employee number, TIN, SSNIT number, department), filters
 * (on the payroll or not, payment method) and the sorted column live in the
 * URL. A profile whose employee has payslips can't be deleted; the server
 * says which of a selection it refused and why.
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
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
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import {
  PAYMENT_METHODS,
  PAYMENT_METHOD_LABELS,
  PAYROLL_APP,
  PAY_LIMITS,
  bulkDeleteProfiles,
  formatMoney,
  listProfiles,
  type BulkDeleteResult,
  type PaymentMethod,
  type ProfileListItem,
} from "@/lib/payroll";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = {
  q: "",
  on_payroll: "",
  method: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

const PAYROLL_OPTIONS = [
  { value: "", label: "On and off the payroll" },
  { value: "yes", label: "On the payroll" },
  { value: "no", label: "Off the payroll" },
];

const METHOD_OPTIONS = [
  { value: "", label: "Every payment method" },
  ...PAYMENT_METHODS.map((m) => ({ value: m, label: PAYMENT_METHOD_LABELS[m] })),
];

function ProfileListInner() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const perms = useAppPermissions(PAYROLL_APP);

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);

  const params = {
    q: filters.q.trim() || undefined,
    on_payroll: filters.on_payroll === "" ? undefined : filters.on_payroll === "yes",
    payment_method: (filters.method || undefined) as PaymentMethod | undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.payroll.profiles.list(params),
    queryFn: () => listProfiles(params),
  });
  const rows = data?.items ?? [];
  const allOnPageSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };
  const onSort = (field: string) => changeFilters({ ...nextSort(sortState, field), page: 1 });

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

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteProfiles([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result);
      queryClient.invalidateQueries({ queryKey: queryKeys.payroll.profiles.all() });
    },
  });

  const filtered = Boolean(filters.q) || Boolean(filters.on_payroll) || Boolean(filters.method);
  const colSpan = perms.canDelete ? 8 : 7;

  return (
    <>
      <ListPage
        title="Pay profiles"
        crumbs={[{ label: "Employees", href: "/hr" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && perms.canDelete && (
              <GhostButton onClick={() => setConfirmOpen(true)}>Delete ({selected.size})</GhostButton>
            )}
            {perms.canCreate && (
              <PrimaryButton onClick={() => router.push("/payroll/profiles/new")}>
                <Plus className="size-3.5" aria-hidden="true" />
                New pay profile
              </PrimaryButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search name, number, TIN, SSNIT…"
              aria-label="Search pay profiles"
              maxLength={PAY_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <SearchableSelect
              className="sm:w-52"
              value={filters.on_payroll}
              onChange={(v) => changeFilters({ on_payroll: v, page: 1 })}
              options={PAYROLL_OPTIONS}
              placeholder="On and off the payroll"
              searchPlaceholder="Search…"
            />
            <SearchableSelect
              className="sm:w-52"
              value={filters.method}
              onChange={(v) => changeFilters({ method: v, page: 1 })}
              options={METHOD_OPTIONS}
              placeholder="Every payment method"
              searchPlaceholder="Search…"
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
              noun="pay profiles"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the pay profiles.")}
          </div>
        )}
        {deleteResult && (
          <div role="status" className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm">
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} pay profile{deleteResult.deleted === 1 ? "" : "s"} deleted.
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
          minWidth="min-w-[900px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    disabled={rows.length === 0}
                    aria-label="Select all pay profiles on this page"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="employee" state={sortState} onSort={onSort}>
                Employee
              </SortableTh>
              <SortableTh field="employee_number" state={sortState} onSort={onSort}>
                Number
              </SortableTh>
              <SortableTh field="department" state={sortState} onSort={onSort}>
                Department
              </SortableTh>
              <SortableTh field="basic_salary" state={sortState} onSort={onSort} align="right">
                Basic salary
              </SortableTh>
              <SortableTh field="payment_method" state={sortState} onSort={onSort}>
                Paid by
              </SortableTh>
              <Th>Allowances / deductions</Th>
              <SortableTh field="on_payroll" state={sortState} onSort={onSort}>
                Payroll
              </SortableTh>
            </>
          }
        >
          {rows.map((r) => (
            <ProfileRow
              key={r.id}
              row={r}
              selectable={perms.canDelete}
              selected={selected.has(r.id)}
              onToggle={() => toggleOne(r.id)}
              onOpen={() => router.push(`/payroll/profiles/${r.id}`)}
            />
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colSpan} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading pay profiles…"
                    : filtered
                      ? "No pay profiles match these filters."
                      : "No pay profiles yet. Add one for each employee to pay."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} pay profile${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            The salary, payment details and allowances are removed for good. A profile whose employee has
            payslips can&apos;t be deleted: take them off the payroll instead.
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

function ProfileRow({
  row,
  selectable,
  selected,
  onToggle,
  onOpen,
}: {
  row: ProfileListItem;
  selectable: boolean;
  selected: boolean;
  onToggle: () => void;
  onOpen: () => void;
}) {
  const flags = [row.ssnit_exempt && "SSNIT exempt", row.paye_exempt && "PAYE exempt"].filter(Boolean).join(" · ");
  return (
    <Tr highlight={selected} onClick={onOpen}>
      {selectable && (
        <Td>
          <input
            type="checkbox"
            checked={selected}
            onChange={onToggle}
            onClick={(e) => e.stopPropagation()}
            aria-label={`Select the pay profile of ${row.employee.name}`}
            className="size-3.5 cursor-pointer"
          />
        </Td>
      )}
      <Td className="max-w-[16rem]">
        <span className="block truncate font-medium" title={row.employee.name}>
          {row.employee.name}
        </span>
        {(flags || !row.employee_active) && (
          <span className="block truncate text-xs text-muted-foreground">
            {[!row.employee_active && "Inactive employee", flags].filter(Boolean).join(" · ")}
          </span>
        )}
      </Td>
      <Td className="whitespace-nowrap font-mono text-xs">{row.employee_number ?? "—"}</Td>
      <Td className="max-w-[12rem] truncate" title={row.department ?? undefined}>
        {row.department ?? <span className="text-muted-foreground">—</span>}
      </Td>
      <Td align="right" className="tabular-nums">
        {formatMoney(row.basic_salary)}
      </Td>
      <Td className="whitespace-nowrap">{PAYMENT_METHOD_LABELS[row.payment_method]}</Td>
      <Td className="tabular-nums">
        {row.allowances} / {row.deductions}
      </Td>
      <Td>
        <StatusPill tone={row.on_payroll ? "good" : "neutral"}>{row.on_payroll ? "On" : "Off"}</StatusPill>
      </Td>
    </Tr>
  );
}

export function ProfileListContent() {
  return (
    <PermissionGate appId={PAYROLL_APP} action="read" fallback={<AccessDenied />}>
      <ProfileListInner />
    </PermissionGate>
  );
}
