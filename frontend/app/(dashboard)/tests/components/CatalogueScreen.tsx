"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { queryKeys } from "@/lib/query-keys";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import {
  AddButton,
  AddRow,
  EditActions,
  Field,
  Panel,
  Row,
  RowActions,
  SearchBox,
  Table,
  Td,
  Th,
  Dash,
  inputClass,
} from "./config-ui";
import { EmptyState, ErrorState, TableSkeleton } from "./shared";

export interface CatalogueRow {
  id: string;
  name: string;
  is_active: boolean;
  notes?: string | null;
}

/**
 * One screen for the module's simple name catalogues: locations, colony
 * statuses, procedure types. Written once so they cannot drift — the same Add
 * row, the same Edit and Delete, and the same server rule behind Delete
 * (refused while anything points at the row). No status or deactivate (Nii,
 * 2026-10-09): an entry is either in the list or deleted.
 */
export function CatalogueScreen<T extends CatalogueRow>({
  title,
  hint,
  singular,
  list,
  create,
  update,
  remove,
  withNotes = false,
}: {
  title: string;
  hint?: string;
  singular: string;
  list: () => Promise<T[]>;
  create: (body: { name: string; notes?: string | null }) => Promise<T>;
  update: (id: string, body: { name?: string; notes?: string | null }) => Promise<T>;
  remove: (id: string) => Promise<void>;
  withNotes?: boolean;
  /** Kept for the callers that still pass it; the screen is always a panel now. */
  embedded?: boolean;
}) {
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [notes, setNotes] = useState("");
  const [search, setSearch] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string; name: string; notes: string } | null>(null);
  const [deleting, setDeleting] = useState<{ id: string; name: string } | null>(null);

  const rows = useQuery({
    queryKey: [...queryKeys.testManagement.all(), "catalogue", title],
    queryFn: list,
  });

  const invalidate = () => qc.invalidateQueries({ queryKey: queryKeys.testManagement.all() });
  const onError = (e: unknown) =>
    setError(e instanceof Error ? e.message : "That could not be saved.");

  const add = useMutation({
    mutationFn: () =>
      create(withNotes ? { name: name.trim(), notes: notes || null } : { name: name.trim() }),
    onSuccess: () => {
      setName("");
      setNotes("");
      setAdding(false);
      setError(null);
      invalidate();
    },
    onError,
  });
  const save = useMutation({
    mutationFn: (row: { id: string; name: string; notes: string }) =>
      update(
        row.id,
        withNotes ? { name: row.name.trim(), notes: row.notes || null } : { name: row.name.trim() },
      ),
    onSuccess: () => {
      setEditing(null);
      setError(null);
      invalidate();
    },
    onError,
  });
  const destroy = useMutation({
    mutationFn: remove,
    onSuccess: () => {
      setDeleting(null);
      setError(null);
      invalidate();
    },
  });

  const all = rows.data ?? [];
  const needle = search.trim().toLowerCase();
  const items = needle ? all.filter((r) => r.name.toLowerCase().includes(needle)) : all;

  return (
    <Panel
      title={title}
      hint={hint}
      actions={
        <>
          {all.length > 8 ? (
            <SearchBox value={search} onChange={setSearch} label={`Search ${title.toLowerCase()}`} />
          ) : null}
          <AddButton label={`Add ${singular.toLowerCase()}`} onClick={() => setAdding((v) => !v)} open={adding} />
        </>
      }
    >
      {adding ? (
        <AddRow
          onSubmit={() => name.trim() && add.mutate()}
          onCancel={() => setAdding(false)}
          pending={add.isPending}
          submitLabel={`Add ${singular.toLowerCase()}`}
        >
          <Field label={`${singular} name`}>
            <input
              autoFocus
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              className={inputClass}
            />
          </Field>
          {withNotes ? (
            <Field label="Notes">
              <input type="text" value={notes} onChange={(e) => setNotes(e.target.value)} className={inputClass} />
            </Field>
          ) : null}
        </AddRow>
      ) : null}

      {error ? (
        <div className="mb-3">
          <ErrorState message={error} />
        </div>
      ) : null}

      {/* Deleting asks first, as every other delete in the module does: the
          bin used to remove the row on one click (Nii's how-to dry run,
          2026-10-12). A refusal (the entry is in use) shows in the dialog. */}
      <ConfirmDialog
        open={deleting !== null}
        title={`Delete “${deleting?.name ?? ""}”?`}
        message="It will be removed from this list for everyone. An entry still in use cannot be deleted."
        confirmLabel="Delete"
        destructive
        pending={destroy.isPending}
        error={destroy.error}
        onConfirm={() => deleting && destroy.mutate(deleting.id)}
        onCancel={() => setDeleting(null)}
      />

      {rows.isLoading ? <TableSkeleton /> : null}
      {rows.isError ? <ErrorState message={`${title} could not be loaded.`} /> : null}

      {rows.data && all.length === 0 ? (
        <EmptyState title={`No ${title.toLowerCase()} yet`} detail={`Use “Add ${singular.toLowerCase()}” to create the first.`} />
      ) : null}
      {all.length > 0 && items.length === 0 ? (
        <EmptyState title="No match" detail="Clear the search to see every row." />
      ) : null}

      {items.length > 0 ? (
        <Table
          head={
            <>
              <Th>{singular}</Th>
              {withNotes ? <Th>Notes</Th> : null}
              <Th className="w-44 text-right">
                <span className="sr-only">Actions</span>
              </Th>
            </>
          }
        >
          {items.map((row) =>
            editing?.id === row.id ? (
              <Row key={row.id}>
                <Td>
                  <input
                    autoFocus
                    type="text"
                    aria-label={`${singular} name`}
                    value={editing.name}
                    onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                    className={inputClass}
                  />
                </Td>
                {withNotes ? (
                  <Td>
                    <input
                      type="text"
                      aria-label="Notes"
                      value={editing.notes}
                      onChange={(e) => setEditing({ ...editing, notes: e.target.value })}
                      className={inputClass}
                    />
                  </Td>
                ) : null}
                <Td>
                  <EditActions
                    pending={save.isPending}
                    onSave={() => editing.name.trim() && save.mutate(editing)}
                    onCancel={() => setEditing(null)}
                  />
                </Td>
              </Row>
            ) : (
              <Row key={row.id} inactive={!row.is_active}>
                <Td className="font-medium text-foreground">{row.name}</Td>
                {withNotes ? <Td className="text-muted-foreground">{row.notes || <Dash />}</Td> : null}
                <Td>
                  <RowActions
                    name={row.name}
                    onEdit={() => setEditing({ id: row.id, name: row.name, notes: row.notes ?? "" })}
                    onDelete={() => {
                      destroy.reset();
                      setDeleting({ id: row.id, name: row.name });
                    }}
                  />
                </Td>
              </Row>
            ),
          )}
        </Table>
      ) : null}
    </Panel>
  );
}
