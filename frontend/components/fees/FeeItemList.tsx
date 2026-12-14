"use client";

/**
 * Fee items ("Tuition", "Feeding", "Transport"): what a bill line charges
 * for, and the income account it books to. Edited in a dialog. An item used
 * by a fee structure can't be deleted (mark it inactive instead); the API
 * says so and the message is shown as it comes.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  CheckField,
  ErpInput,
  ErpTextarea,
  Field,
  FilterCheck,
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import {
  FEE_LIMITS,
  bulkDeleteItems,
  createItem,
  deleteItem,
  fetchIncomeAccounts,
  listItems,
  updateItem,
  type BulkDeleteResult,
  type FeeItem,
  type FeeItemInput,
} from "@/lib/fees";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = { q: "", inactive: false, sort: "", dir: "asc" as SortDir };

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

// Structure lines, optional-item choices, discounts and bill lines.
const usedLabel = (n: number) => `${n} place${n === 1 ? "" : "s"}`;

// ── Dialog ────────────────────────────────────────────────────────────────────

function ItemDialog({
  open,
  item,
  onClose,
  onSaved,
}: {
  open: boolean;
  /** null: a new item. */
  item: FeeItem | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  return (
    <Modal open={open} onClose={onClose} title={item ? `Edit ${item.name}` : "New fee item"} maxWidth="max-w-lg">
      {open && <ItemFields item={item} onClose={onClose} onSaved={onSaved} />}
    </Modal>
  );
}

function ItemFields({
  item,
  onClose,
  onSaved,
}: {
  item: FeeItem | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(item?.name ?? "");
  const [accountId, setAccountId] = useState(item?.income_account.id ?? "");
  const [description, setDescription] = useState(item?.description ?? "");
  const [isActive, setIsActive] = useState(item?.is_active ?? true);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const { data: accounts } = useQuery({
    queryKey: queryKeys.fees.incomeAccounts(),
    queryFn: fetchIncomeAccounts,
  });
  const accountOptions = useMemo(() => {
    const list = (accounts ?? []).map((a) => ({ value: a.id, label: `${a.code} ${a.name}` }));
    if (item && !list.some((o) => o.value === item.income_account.id)) {
      list.unshift({
        value: item.income_account.id,
        label: `${item.income_account.code} ${item.income_account.name}`,
      });
    }
    return list;
  }, [accounts, item]);

  const dirty = item
    ? name.trim() !== item.name ||
      accountId !== item.income_account.id ||
      description.trim() !== (item.description ?? "") ||
      isActive !== item.is_active
    : true;

  const mutation = useMutation({
    mutationFn: () => {
      const body: FeeItemInput = {
        name: name.trim(),
        income_account_id: accountId,
        description: description.trim() || null,
        is_active: isActive,
      };
      return item ? updateItem(item.id, body) : createItem(body);
    },
    onSuccess: () => {
      toast("Saved");
      onSaved();
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the fee item."));
    },
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const next: FieldErrors = {};
    if (!name.trim()) next.name = "Name is required.";
    if (!accountId) next.income_account_id = "Choose the income account.";
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length) return;
    mutation.mutate();
  };

  const change = (field: string) => setErrors((prev) => clearField(prev, field));

  return (
    <form onSubmit={submit} className="space-y-4">
      {formError && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {formError}
        </div>
      )}
      <Field label="Name" required>
        <ErpInput
          value={name}
          maxLength={FEE_LIMITS.itemName}
          autoFocus
          placeholder="Tuition"
          onChange={(e) => {
            setName(e.target.value);
            change("name");
          }}
        />
        <FieldError message={errors.name} />
      </Field>
      <Field
        label="Income account"
        required
        htmlFor="fee-item-account"
        help="Bill lines for this item are booked to it."
      >
        <SearchableSelect
          id="fee-item-account"
          value={accountId}
          onChange={(v) => {
            setAccountId(v);
            change("income_account_id");
          }}
          options={accountOptions}
          placeholder={accounts === undefined ? "Loading accounts…" : "Choose an income account"}
          searchPlaceholder="Search accounts…"
        />
        {accounts !== undefined && accounts.length === 0 && (
          <p className="mt-1 text-xs text-muted-foreground">
            No active income accounts yet. Ask your accountant to add one in Accounting.
          </p>
        )}
        <FieldError message={errors.income_account_id} />
      </Field>
      <Field label="Description">
        <ErpTextarea
          rows={2}
          value={description}
          maxLength={FEE_LIMITS.itemDescription}
          onChange={(e) => {
            setDescription(e.target.value);
            change("description");
          }}
        />
        <FieldError message={errors.description} />
      </Field>
      <CheckField
        label="Active"
        help="An inactive item stays on the structures and bills that have it but can't be added to new ones."
        checked={isActive}
        onChange={(v) => {
          setIsActive(v);
          change("is_active");
        }}
      />
      <div className="flex justify-end gap-2 pt-1">
        <GhostButton onClick={onClose}>Cancel</GhostButton>
        <PrimaryButton
          type="submit"
          disabled={mutation.isPending || !dirty}
          title={!dirty ? "Nothing has changed yet" : undefined}
        >
          {mutation.isPending ? "Saving…" : item ? "Save changes" : "Create"}
        </PrimaryButton>
      </div>
    </form>
  );
}

// ── List ──────────────────────────────────────────────────────────────────────

function FeeItemInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("fees").has("configure");

  const [editing, setEditing] = useState<FeeItem | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [toDelete, setToDelete] = useState<FeeItem | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmBulk, setConfirmBulk] = useState(false);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);

  const params = { includeInactive: filters.inactive, q: filters.q.trim() || undefined };
  const { data: items, error } = useQuery({
    queryKey: queryKeys.fees.items(params),
    queryFn: () => listItems(params),
  });

  const sortState = { sort: filters.sort, dir: filters.dir };
  const rows = useMemo(() => {
    const list = items ?? [];
    if (!filters.sort) return list;
    return sortRows(list, { sort: filters.sort, dir: filters.dir }, {
      name: (i) => i.name,
      account: (i) => i.income_account.code,
      is_active: (i) => i.is_active,
      usage_count: (i) => i.usage_count,
    });
  }, [items, filters.sort, filters.dir]);

  const selectable = rows.filter((r) => r.usage_count === 0);
  const allSelected = selectable.length > 0 && selectable.every((r) => selected.has(r.id));

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["fees", "items"] });
    queryClient.invalidateQueries({ queryKey: queryKeys.fees.structures.all() });
  };

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteItem(id),
    onSuccess: () => {
      setToDelete(null);
      invalidate();
      toast("Deleted");
    },
  });

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteItems([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmBulk(false);
      setDeleteResult(result);
      invalidate();
    },
  });

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };
  const onSort = (field: string) => setFilters(nextSort(sortState, field));

  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const toggleAll = () =>
    setSelected(allSelected ? new Set() : new Set(selectable.map((r) => r.id)));

  const open = (item: FeeItem | null) => {
    setEditing(item);
    setDialogOpen(true);
  };

  const colSpan = canConfigure ? 7 : 5;

  return (
    <>
      <ListPage
        title="Fee items"
        crumbs={[{ label: "Fees", href: "/fees" }]}
        actions={
          canConfigure ? (
            <div className="flex flex-wrap items-center gap-2">
              {selected.size > 0 && (
                <GhostButton onClick={() => setConfirmBulk(true)}>Delete ({selected.size})</GhostButton>
              )}
              <PrimaryButton onClick={() => open(null)}>New Fee Item</PrimaryButton>
            </div>
          ) : undefined
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search by name…"
              aria-label="Search fee items"
              maxLength={FEE_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <FilterCheck
              label="Show inactive"
              checked={filters.inactive}
              onChange={(v) => changeFilters({ inactive: v })}
            />
          </>
        }
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the fee items.")}
          </div>
        )}
        {deleteResult && (
          <div
            role="status"
            className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm"
          >
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} fee item{deleteResult.deleted === 1 ? "" : "s"} deleted.
                {deleteResult.failed.length > 0 &&
                  ` ${deleteResult.failed.length} could not be deleted:`}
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
          minWidth="min-w-[780px]"
          head={
            <>
              {canConfigure && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    onChange={toggleAll}
                    disabled={selectable.length === 0}
                    aria-label="Select all"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="account" state={sortState} onSort={onSort}>Income account</SortableTh>
              <Th>Description</Th>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>Status</SortableTh>
              <SortableTh field="usage_count" state={sortState} onSort={onSort} align="right">
                Used in
              </SortableTh>
              {canConfigure && <Th className="w-0"><span className="sr-only">Actions</span></Th>}
            </>
          }
        >
          {rows.map((item) => (
            <Tr key={item.id} highlight={selected.has(item.id)}>
              {canConfigure && (
                <Td>
                  <input
                    type="checkbox"
                    checked={selected.has(item.id)}
                    disabled={item.usage_count > 0}
                    title={item.usage_count > 0 ? `Used in ${usedLabel(item.usage_count)}.` : undefined}
                    onChange={() => toggleOne(item.id)}
                    aria-label={`Select ${item.name}`}
                    className="size-3.5 cursor-pointer disabled:cursor-not-allowed"
                  />
                </Td>
              )}
              <Td className="max-w-[16rem] truncate font-medium" title={item.name}>{item.name}</Td>
              <Td className="max-w-[16rem] truncate" title={`${item.income_account.code} ${item.income_account.name}`}>
                <span className="tabular-nums text-muted-foreground">{item.income_account.code}</span>{" "}
                {item.income_account.name}
              </Td>
              <Td className="max-w-[18rem] truncate text-muted-foreground" title={item.description ?? undefined}>
                {item.description || "—"}
              </Td>
              <Td>
                {item.is_active ? (
                  <StatusPill tone="good">Active</StatusPill>
                ) : (
                  <StatusPill tone="neutral">Inactive</StatusPill>
                )}
              </Td>
              <Td align="right" className="tabular-nums">{item.usage_count}</Td>
              {canConfigure && (
                <Td>
                  <div className="flex items-center justify-end gap-1">
                    <button
                      type="button"
                      aria-label={`Edit ${item.name}`}
                      title="Edit"
                      onClick={() => open(item)}
                      className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <Pencil className="size-3.5" />
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete ${item.name}`}
                      title={
                        item.usage_count > 0
                          ? `Used in ${usedLabel(item.usage_count)}. Mark it inactive instead.`
                          : "Delete"
                      }
                      disabled={item.usage_count > 0}
                      onClick={() => {
                        deleteMutation.reset();
                        setToDelete(item);
                      }}
                      className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </div>
                </Td>
              )}
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colSpan} align="center">
                <span className="text-muted-foreground">
                  {items === undefined && !error
                    ? "Loading fee items…"
                    : filters.q
                      ? "No fee item matches this search."
                      : "No fee items yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ItemDialog
        open={dialogOpen}
        item={editing}
        onClose={() => setDialogOpen(false)}
        onSaved={() => {
          setDialogOpen(false);
          invalidate();
        }}
      />
      <ConfirmDialog
        open={toDelete !== null}
        title={`Delete ${toDelete?.name ?? "fee item"}?`}
        message="The item is removed for good. An item used by a fee structure can't be deleted; mark it inactive instead."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
      <ConfirmDialog
        open={confirmBulk}
        title={`Delete ${selected.size} fee item${selected.size === 1 ? "" : "s"}?`}
        message="They are removed for good. Any the server finds in use are kept and listed."
        confirmLabel="Delete"
        destructive
        pending={bulkMutation.isPending}
        error={bulkMutation.error ?? undefined}
        onConfirm={() => bulkMutation.mutate()}
        onCancel={() => {
          bulkMutation.reset();
          setConfirmBulk(false);
        }}
      />
    </>
  );
}

export function FeeItemList() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <FeeItemInner />
    </PermissionGate>
  );
}
