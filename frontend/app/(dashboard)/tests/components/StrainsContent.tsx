"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { queryKeys } from "@/lib/query-keys";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { getSpeciesList } from "@/lib/hr";
import { createStrain, deleteStrain, getStrains, updateStrain } from "@/lib/test-management";
import {
  AddButton,
  AddRow,
  Field,
  Panel,
  Row,
  RowActions,
  EditActions,
  SearchBox,
  Table,
  Td,
  Th,
  inputClass,
} from "./config-ui";
import { EmptyState, ErrorState, TableSkeleton } from "./shared";

export function StrainsContent() {
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [speciesId, setSpeciesId] = useState("");
  const [name, setName] = useState("");
  const [search, setSearch] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string; name: string; speciesId: string } | null>(null);
  const [deleting, setDeleting] = useState<{ id: string; name: string } | null>(null);

  const species = useQuery({ queryKey: queryKeys.hr.species(), queryFn: () => getSpeciesList() });
  const strains = useQuery({
    queryKey: queryKeys.testManagement.strains({ include_inactive: true }),
    queryFn: () => getStrains({ include_inactive: true }),
  });
  const speciesOptions = (species.data ?? []).map((s) => ({ value: s.id, label: s.name }));

  const invalidate = () => qc.invalidateQueries({ queryKey: queryKeys.testManagement.all() });
  const onError = (e: unknown) =>
    setError(e instanceof Error ? e.message : "That could not be saved.");

  const create = useMutation({
    mutationFn: createStrain,
    onSuccess: () => {
      setName("");
      setAdding(false);
      setError(null);
      invalidate();
    },
    onError,
  });
  const rename = useMutation({
    // The species too: a strain put under the wrong species had no way back
    // but delete and re-add (Nii, 2026-10-15). Sent only when it changed, so
    // a plain rename stays a rename — the server refuses a move for a strain
    // an animal carries, and that must not stop renaming it.
    mutationFn: ({ id, name, speciesId }: { id: string; name: string; speciesId: string }) => {
      const current = (strains.data ?? []).find((s) => s.id === id);
      const moved = current !== undefined && speciesId !== current.species_id;
      return updateStrain(id, { name: name.trim(), ...(moved ? { species_id: speciesId } : {}) });
    },
    onSuccess: () => {
      // Back to the plain row, as the other catalogues do: the saved name
      // stayed in an open text box, and read as not yet saved.
      setEditing(null);
      setError(null);
      invalidate();
    },
    onError,
  });
  const destroy = useMutation({
    mutationFn: deleteStrain,
    onSuccess: () => {
      setDeleting(null);
      setError(null);
      invalidate();
    },
  });

  const all = strains.data ?? [];
  const needle = search.trim().toLowerCase();
  const rows = needle
    ? all.filter(
        (s) => s.name.toLowerCase().includes(needle) || (s.species?.name ?? "").toLowerCase().includes(needle),
      )
    : all;

  return (
    <Panel
      title="Strains"
      hint="Strains within a species: Beagle, Sprague-Dawley, Cynomolgus."
      actions={
        <>
          {all.length > 8 ? <SearchBox value={search} onChange={setSearch} label="Search strains" /> : null}
          <AddButton label="Add strain" onClick={() => setAdding((v) => !v)} open={adding} />
        </>
      }
    >
      {adding ? (
        <AddRow
          onSubmit={() => speciesId && name.trim() && create.mutate({ species_id: speciesId, name: name.trim() })}
          onCancel={() => setAdding(false)}
          pending={create.isPending}
          submitLabel="Add strain"
        >
          <Field label="Species" className="max-w-xs">
            <SearchableSelect
              value={speciesId}
              onChange={setSpeciesId}
              options={speciesOptions}
              placeholder="Pick a species"
              searchPlaceholder="Search species…"
            />
          </Field>
          <Field label="Strain name">
            <input
              autoFocus
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              className={inputClass}
            />
          </Field>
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

      {strains.isLoading ? <TableSkeleton /> : null}
      {strains.isError ? <ErrorState message="Strains could not be loaded." /> : null}
      {strains.data && all.length === 0 ? (
        <EmptyState title="No strains yet" detail="Use “Add strain” to create the first." />
      ) : null}

      {rows.length > 0 ? (
        <Table
          head={
            <>
              <Th>Strain</Th>
              <Th>Species</Th>
              <Th className="w-44 text-right">
                <span className="sr-only">Actions</span>
              </Th>
            </>
          }
        >
          {rows.map((s) =>
            editing?.id === s.id ? (
              <Row key={s.id}>
                <Td>
                  <input
                    autoFocus
                    type="text"
                    aria-label="Strain name"
                    value={editing.name}
                    onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                    className={inputClass}
                  />
                </Td>
                <Td>
                  <label className="sr-only" htmlFor={`strain-species-${s.id}`}>
                    Species
                  </label>
                  <SearchableSelect
                    id={`strain-species-${s.id}`}
                    value={editing.speciesId}
                    onChange={(v) => setEditing({ ...editing, speciesId: v })}
                    options={speciesOptions}
                    searchPlaceholder="Search species…"
                    className="min-w-44"
                    floating
                  />
                </Td>
                <Td>
                  <EditActions
                    pending={rename.isPending}
                    onSave={() => editing.name.trim() && editing.speciesId && rename.mutate(editing)}
                    onCancel={() => setEditing(null)}
                  />
                </Td>
              </Row>
            ) : (
              <Row key={s.id} inactive={!s.is_active}>
                <Td className="font-medium text-foreground">{s.name}</Td>
                <Td className="text-muted-foreground">{s.species?.name ?? "—"}</Td>
                <Td>
                  <RowActions
                    name={s.name}
                    onEdit={() => setEditing({ id: s.id, name: s.name, speciesId: s.species_id })}
                    onDelete={() => {
                      destroy.reset();
                      setDeleting({ id: s.id, name: s.name });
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
