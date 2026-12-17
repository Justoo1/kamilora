"use client";

/**
 * Family accounts (School → Portal → Accounts): every guardian and student
 * who has been invited to the portal, with their state.
 *
 * Search, kind and state filters, the sorted column and the page live in the
 * URL (CB-16). Rows can be deleted together (the family loses the sign-in;
 * the student and the guardian's contact stay). "Invite guardians" invites a
 * whole school, grade levels or classes at once after a preview.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MailPlus, X } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  FilterBar,
  FilterInput,
  FilterSelect,
  GhostButton,
  ListTable,
  PageHeader,
  Pager,
  PrimaryButton,
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import {
  KIND_LABELS,
  PORTAL_APP,
  PORTAL_LIMITS,
  STATE_FILTERS,
  STATE_LABELS,
  bulkDeleteAccounts,
  fetchAccounts,
  resendInvitation,
  switchOff,
  switchOn,
  type AccountListItem,
  type AccountState,
  type PortalKind,
} from "@/lib/portal";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

import { BulkInviteDialog } from "./BulkInviteDialog";
import { StateBadge, plural } from "./shared";

const PAGE_SIZE = 25;
const KINDS = Object.keys(KIND_LABELS) as PortalKind[];

const FILTER_DEFAULTS = {
  q: "",
  kind: "",
  state: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

type RowAction = { kind: "resend" | "off" | "on"; row: AccountListItem };

/** Where a row's name leads: the student's page (a guardian's first child). */
function recordHref(row: AccountListItem): string | null {
  const studentId = row.student_id ?? row.students[0]?.id;
  return studentId ? `/school/students/${studentId}` : null;
}

function AccountListInner() {
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions(PORTAL_APP);
  const canManage = perms.has("manage");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [skipped, setSkipped] = useState<string[]>([]);
  const [inviting, setInviting] = useState(false);
  const [action, setAction] = useState<RowAction | null>(null);

  const kind = KINDS.includes(filters.kind as PortalKind) ? (filters.kind as PortalKind) : undefined;
  const state = STATE_FILTERS.includes(filters.state as AccountState) ? (filters.state as AccountState) : undefined;
  const params = {
    q: filters.q.trim() || undefined,
    kind,
    state,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const filtered = Boolean(params.q || kind || state);
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.portal.accounts.list(params),
    queryFn: () => fetchAccounts(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const refresh = () => queryClient.invalidateQueries({ queryKey: queryKeys.portal.accounts.all() });

  const remove = useMutation({
    mutationFn: () => bulkDeleteAccounts([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmDelete(false);
      setSkipped(result.skipped);
      if (result.done > 0) toast(`${plural(result.done, "account")} deleted`);
      refresh();
    },
  });

  const act = useMutation({
    mutationFn: ({ kind: k, row }: RowAction) =>
      k === "resend" ? resendInvitation(row.id) : k === "off" ? switchOff(row.id) : switchOn(row.id),
    onSuccess: (result) => {
      setAction(null);
      toast(result.message);
      refresh();
    },
  });

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters({ page: 1, ...patch });
  };
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));

  const allOnPageSelected = rows.length > 0 && rows.every((row) => selected.has(row.id));
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) rows.forEach((row) => next.delete(row.id));
      else rows.forEach((row) => next.add(row.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const selectable = perms.canDelete;
  const colCount = selectable ? 9 : 8;

  const rowActions = (row: AccountListItem) => {
    const buttons: React.ReactNode[] = [];
    if ((row.state === "invited" || row.state === "expired") && perms.canUpdate) {
      buttons.push(
        <GhostButton key="resend" onClick={() => setAction({ kind: "resend", row })}>
          Resend
        </GhostButton>,
      );
    }
    if (canManage && row.state === "off") {
      buttons.push(
        <GhostButton key="on" onClick={() => setAction({ kind: "on", row })}>
          Switch on
        </GhostButton>,
      );
    } else if (canManage && row.state !== "none" && row.state !== "staff") {
      buttons.push(
        <GhostButton key="off" onClick={() => setAction({ kind: "off", row })}>
          Switch off
        </GhostButton>,
      );
    }
    return buttons.length > 0 ? <div className="flex flex-wrap justify-end gap-1.5">{buttons}</div> : null;
  };

  const actionText = (a: RowAction) => {
    const name = a.row.name || a.row.email || "this account";
    if (a.kind === "resend")
      return {
        title: "Send the invitation again?",
        message: `A new link goes to ${a.row.email}. The link sent before stops working.`,
        label: "Send invitation",
      };
    if (a.kind === "off")
      return {
        title: `Switch off ${name}'s account?`,
        message:
          "They are signed out everywhere at once and can't sign in until the account is switched back on. Nothing is deleted.",
        label: "Switch off",
      };
    return {
      title: `Switch ${name}'s account back on?`,
      message: "They can sign in again with the password they chose.",
      label: "Switch on",
    };
  };

  return (
    <>
      <div className="flex h-full min-h-0 min-w-0 flex-col">
        <PageHeader
          title="Family accounts"
          crumbs={[{ label: "School", href: "/school" }]}
          actions={
            perms.canCreate ? (
              <PrimaryButton onClick={() => setInviting(true)}>
                <MailPlus className="size-3.5" aria-hidden="true" />
                Invite guardians
              </PrimaryButton>
            ) : undefined
          }
        />

        <FilterBar>
          <FilterInput
            type="search"
            className="sm:w-72"
            placeholder="Search by name or email"
            aria-label="Search accounts"
            maxLength={PORTAL_LIMITS.search}
            value={filters.q}
            onChange={(e) => changeFilters({ q: e.target.value })}
          />
          <FilterSelect aria-label="Kind" value={kind ?? ""} onChange={(e) => changeFilters({ kind: e.target.value })}>
            <option value="">Any kind</option>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {KIND_LABELS[k]}s
              </option>
            ))}
          </FilterSelect>
          <FilterSelect aria-label="State" value={state ?? ""} onChange={(e) => changeFilters({ state: e.target.value })}>
            <option value="">Any state</option>
            {STATE_FILTERS.map((s) => (
              <option key={s} value={s}>
                {STATE_LABELS[s]}
              </option>
            ))}
          </FilterSelect>
        </FilterBar>

        {selectable && selected.size > 0 && (
          <div
            role="group"
            aria-label="Selected accounts"
            className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-primary/5 px-4 py-2 text-[13px]"
          >
            <span className="font-medium text-foreground">{selected.size} selected</span>
            <GhostButton
              onClick={() => {
                remove.reset();
                setConfirmDelete(true);
              }}
            >
              Delete ({selected.size})
            </GhostButton>
            <button
              type="button"
              onClick={() => setSelected(new Set())}
              className="ml-auto flex items-center gap-1 text-muted-foreground hover:text-foreground"
            >
              <X className="size-3.5" aria-hidden="true" />
              Clear selection
            </button>
          </div>
        )}

        <div className="min-h-0 min-w-0 flex-1 overflow-auto bg-card">
          {skipped.length > 0 && (
            <div role="status" className="flex items-start gap-3 border-b border-amber-500/30 bg-amber-500/5 px-6 py-3 text-sm">
              <ul className="flex-1 list-disc pl-4 text-foreground">
                {skipped.map((reason, i) => (
                  <li key={i}>{reason}</li>
                ))}
              </ul>
              <button
                type="button"
                aria-label="Dismiss"
                title="Dismiss"
                onClick={() => setSkipped([])}
                className="text-muted-foreground hover:text-foreground"
              >
                <X className="size-4" aria-hidden="true" />
              </button>
            </div>
          )}
          {error && (
            <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
              {formErrorFrom(error, "Couldn't load the accounts.")}
            </div>
          )}
          <ListTable
            minWidth="min-w-[1080px]"
            head={
              <>
                {selectable && (
                  <Th className="w-10">
                    <input
                      type="checkbox"
                      aria-label="Select every account on this page"
                      checked={allOnPageSelected}
                      onChange={toggleAll}
                      className="size-3.5 cursor-pointer"
                    />
                  </Th>
                )}
                <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
                <SortableTh field="email" state={sortState} onSort={onSort}>Email</SortableTh>
                <SortableTh field="kind" state={sortState} onSort={onSort}>Kind</SortableTh>
                <Th>Students</Th>
                <Th>State</Th>
                <SortableTh field="invited_at" state={sortState} onSort={onSort}>Invited</SortableTh>
                <SortableTh field="last_login" state={sortState} onSort={onSort}>Last sign-in</SortableTh>
                <Th>
                  <span className="sr-only">Actions</span>
                </Th>
              </>
            }
          >
            {rows.map((row) => {
              const href = recordHref(row);
              const students = row.students.map((s) => s.name).join(", ");
              return (
                <Tr key={row.id} highlight={selected.has(row.id)}>
                  {selectable && (
                    <Td>
                      <input
                        type="checkbox"
                        aria-label={`Select ${row.name}`}
                        checked={selected.has(row.id)}
                        onChange={() => toggleOne(row.id)}
                        className="size-3.5 cursor-pointer"
                      />
                    </Td>
                  )}
                  <Td className="max-w-[14rem]">
                    {href ? (
                      <Link
                        href={href}
                        title={row.name}
                        className="block truncate font-medium text-primary underline-offset-2 hover:underline"
                      >
                        {row.name}
                      </Link>
                    ) : (
                      <span className="block truncate font-medium" title={row.name}>
                        {row.name}
                      </span>
                    )}
                  </Td>
                  <Td className="max-w-[16rem] truncate" title={row.email ?? undefined}>
                    {row.email ?? <span className="text-muted-foreground">No email</span>}
                  </Td>
                  <Td>{KIND_LABELS[row.kind]}</Td>
                  <Td className="max-w-[14rem] truncate" title={students}>
                    {students || <span className="text-muted-foreground">None at the school</span>}
                  </Td>
                  <Td>
                    <StateBadge state={row.state} />
                  </Td>
                  <Td className="whitespace-nowrap text-muted-foreground">
                    {row.invited_at ? formatDateTime(row.invited_at) : "—"}
                  </Td>
                  <Td className="whitespace-nowrap text-muted-foreground">
                    {row.last_login ? formatDateTime(row.last_login) : "Never"}
                  </Td>
                  <Td>{rowActions(row)}</Td>
                </Tr>
              );
            })}
            {rows.length === 0 && (
              <Tr>
                <Td colSpan={colCount} align="center">
                  <span className="text-muted-foreground">
                    {error
                      ? "Nothing to show."
                      : data === undefined
                        ? "Loading accounts…"
                        : filtered
                          ? "No accounts match these filters."
                          : "No family has been invited yet. Invite guardians from here, or from a student's page."}
                  </span>
                </Td>
              </Tr>
            )}
          </ListTable>
        </div>

        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-border bg-card px-4 py-2.5">
          <Pager
            page={data?.page ?? filters.page}
            pages={data?.pages ?? 1}
            size={data?.size ?? PAGE_SIZE}
            total={data?.total ?? 0}
            busy={isFetching}
            noun={filtered ? "matching accounts" : "accounts"}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        </div>
      </div>

      {inviting && (
        <BulkInviteDialog
          onDone={() => refresh()}
          onClose={() => setInviting(false)}
        />
      )}

      {action && (
        <ConfirmDialog
          open
          title={actionText(action).title}
          message={actionText(action).message}
          confirmLabel={actionText(action).label}
          destructive={action.kind === "off"}
          pending={act.isPending}
          error={act.error ? formErrorFrom(act.error, "That didn't work.") : undefined}
          onConfirm={() => act.mutate(action)}
          onCancel={() => {
            act.reset();
            setAction(null);
          }}
        />
      )}

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete ${plural(selected.size, "account")}?`}
        message="The family can no longer sign in. The students and the guardians' contacts stay, and they can be invited again. A staff member's own sign-in is never deleted from here."
        confirmLabel="Delete accounts"
        destructive
        pending={remove.isPending}
        error={remove.error ? formErrorFrom(remove.error, "Couldn't delete the accounts.") : undefined}
        onConfirm={() => remove.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
    </>
  );
}

export function AccountList() {
  return (
    <PermissionGate appId={PORTAL_APP} action="read" fallback={<AccessDenied />}>
      <AccountListInner />
    </PermissionGate>
  );
}
