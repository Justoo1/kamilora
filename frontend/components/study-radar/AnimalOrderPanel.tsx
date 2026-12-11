"use client";

/**
 * Animal Order: the dosing groups a study runs.
 *
 * The legacy screen had almost no UI of its own here — no tab on the study
 * form at all, just a wizard that dropped in N blank groups (name only; male
 * and female counts were then edited through Odoo's generic backend record
 * view, since no purpose-built form existed). This keeps that "generate N
 * groups at once" shortcut — the same `POST .../animal-groups/bulk` endpoint —
 * alongside real per-row editing the legacy screen never had.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Pencil, Plus, Trash2 } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  createAnimalGroup,
  createAnimalGroupsInBulk,
  deleteAnimalGroup,
  fetchAnimalGroups,
  fetchReferenceValues,
  updateAnimalGroup,
  type AnimalGroup,
  type Study,
} from "@/lib/study-radar";
import { useAppPermissions } from "@/lib/use-app-permissions";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

type FormState = {
  name: string;
  species_id: string;
  male_count: string;
  female_count: string;
};

const EMPTY_FORM: FormState = {
  name: "",
  species_id: "",
  male_count: "0",
  female_count: "0",
};

type BulkFormState = {
  count: string;
  name_prefix: string;
  species_id: string;
  male_count: string;
  female_count: string;
};

const EMPTY_BULK: BulkFormState = {
  count: "4",
  name_prefix: "Group",
  species_id: "",
  male_count: "0",
  female_count: "0",
};

export function AnimalOrderPanel({ study }: { study: Study }) {
  const qc = useQueryClient();
  const permissions = useAppPermissions("study_radar");
  const canManage = permissions.has("manage_animal_groups");

  const { data: groups = [], isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.animalGroups(study.id),
    queryFn: () => fetchAnimalGroups(study.id),
  });
  const { data: species = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.referenceValues("species"),
    queryFn: () => fetchReferenceValues({ domain: "species" }),
    staleTime: 5 * 60 * 1000,
  });
  const speciesLabel = (id: string | null) =>
    species.find((s) => s.id === id)?.label ?? "—";

  const [editing, setEditing] = useState<AnimalGroup | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [showForm, setShowForm] = useState(false);
  const [showBulk, setShowBulk] = useState(false);
  const [bulk, setBulk] = useState<BulkFormState>(EMPTY_BULK);
  const [deleteTarget, setDeleteTarget] = useState<AnimalGroup | null>(null);
  const [error, setError] = useState<string | null>(null);

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: queryKeys.studyRadar.animalGroups(study.id) });

  const { mutate: save, isPending: saving } = useMutation({
    mutationFn: () => {
      const payload = {
        name: form.name,
        species_id: form.species_id || null,
        male_count: Number(form.male_count) || 0,
        female_count: Number(form.female_count) || 0,
      };
      return editing
        ? updateAnimalGroup(study.id, editing.id, payload)
        : createAnimalGroup(study.id, payload);
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const { mutate: runBulk, isPending: bulking } = useMutation({
    mutationFn: () =>
      createAnimalGroupsInBulk(study.id, {
        count: Number(bulk.count) || 1,
        name_prefix: bulk.name_prefix || "Group",
        species_id: bulk.species_id || null,
        male_count: Number(bulk.male_count) || 0,
        female_count: Number(bulk.female_count) || 0,
      }),
    onSuccess: () => {
      invalidate();
      setShowBulk(false);
      setBulk(EMPTY_BULK);
    },
    onError: (err) => setError(messageFor(err)),
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteAnimalGroup(study.id, id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
    onError: (err) => setError(messageFor(err)),
  });

  function openCreate() {
    setEditing(null);
    setForm(EMPTY_FORM);
    setError(null);
    setShowForm(true);
  }

  function openEdit(group: AnimalGroup) {
    setEditing(group);
    setForm({
      name: group.name,
      species_id: group.species_id ?? "",
      male_count: String(group.male_count),
      female_count: String(group.female_count),
    });
    setError(null);
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    setEditing(null);
  }

  const totalMale = groups.reduce((sum, g) => sum + g.male_count, 0);
  const totalFemale = groups.reduce((sum, g) => sum + g.female_count, 0);

  return (
    <div className="p-6">
      <div className="mb-4 flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Animal Order</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {groups.length} group{groups.length === 1 ? "" : "s"} · {totalMale} male ·{" "}
            {totalFemale} female
          </p>
        </div>
        {canManage && (
          <div className="flex items-center gap-2">
            <button
              onClick={() => setShowBulk(true)}
              className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
            >
              Generate groups
            </button>
            <button
              onClick={openCreate}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              <Plus className="size-3.5" />
              Add group
            </button>
          </div>
        )}
      </div>

      {error && (
        <div className="mb-4 flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
          <span className="flex-1">{error}</span>
        </div>
      )}

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : groups.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border py-12 text-center">
          <p className="text-sm text-muted-foreground">No animal groups yet.</p>
        </div>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <th className="py-2 font-medium">Group</th>
              <th className="py-2 font-medium">Species</th>
              <th className="py-2 font-medium">Male</th>
              <th className="py-2 font-medium">Female</th>
              <th className="py-2 font-medium">Total</th>
              {canManage && <th className="w-20 py-2 font-medium" />}
            </tr>
          </thead>
          <tbody>
            {groups.map((group) => (
              <tr key={group.id} className="border-b border-border/50">
                <td className="py-2 font-medium text-foreground">{group.name}</td>
                <td className="py-2">{speciesLabel(group.species_id)}</td>
                <td className="py-2 tabular-nums">{group.male_count}</td>
                <td className="py-2 tabular-nums">{group.female_count}</td>
                <td className="py-2 tabular-nums">
                  {group.male_count + group.female_count}
                </td>
                {canManage && (
                  <td className="py-2">
                    <div className="flex items-center gap-1">
                      <button
                        onClick={() => openEdit(group)}
                        title={`Edit ${group.name}`}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted/50"
                      >
                        <Pencil className="size-3.5" />
                      </button>
                      <button
                        onClick={() => setDeleteTarget(group)}
                        title={`Delete ${group.name}`}
                        className="flex size-7 items-center justify-center rounded-md text-destructive transition-colors hover:bg-destructive/10"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    </div>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <Modal open={showForm} onClose={closeForm} title={editing ? "Edit Group" : "Add Group"}>
        <div className="space-y-3">
          <div>
            <label htmlFor="ag-name" className="mb-1 block text-xs font-medium text-muted-foreground">
              Name
            </label>
            <Input
              id="ag-name"
              value={form.name}
              onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
            />
          </div>
          <div>
            <label htmlFor="ag-species" className="mb-1 block text-xs font-medium text-muted-foreground">
              Species
            </label>
            <select
              id="ag-species"
              value={form.species_id}
              onChange={(e) => setForm((f) => ({ ...f, species_id: e.target.value }))}
              className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
            >
              <option value="">Not set</option>
              {species.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="ag-male" className="mb-1 block text-xs font-medium text-muted-foreground">
                Male count
              </label>
              <Input
                id="ag-male"
                type="number"
                min={0}
                value={form.male_count}
                onChange={(e) => setForm((f) => ({ ...f, male_count: e.target.value }))}
              />
            </div>
            <div>
              <label htmlFor="ag-female" className="mb-1 block text-xs font-medium text-muted-foreground">
                Female count
              </label>
              <Input
                id="ag-female"
                type="number"
                min={0}
                value={form.female_count}
                onChange={(e) => setForm((f) => ({ ...f, female_count: e.target.value }))}
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-1">
            <button
              onClick={closeForm}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium transition-colors hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              onClick={() => form.name.trim() && save()}
              disabled={saving || !form.name.trim()}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground transition-colors disabled:opacity-60"
            >
              {saving ? "Saving…" : "Save"}
            </button>
          </div>
        </div>
      </Modal>

      <Modal open={showBulk} onClose={() => setShowBulk(false)} title="Generate Groups">
        <div className="space-y-3">
          <p className="text-xs text-muted-foreground">
            Creates several identically-sized groups at once — &ldquo;4 groups of 10&rdquo;
            is typed far more often than four distinct groups are.
          </p>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="ag-bulk-count" className="mb-1 block text-xs font-medium text-muted-foreground">
                Count
              </label>
              <Input
                id="ag-bulk-count"
                type="number"
                min={1}
                max={50}
                value={bulk.count}
                onChange={(e) => setBulk((b) => ({ ...b, count: e.target.value }))}
              />
            </div>
            <div>
              <label htmlFor="ag-bulk-prefix" className="mb-1 block text-xs font-medium text-muted-foreground">
                Name prefix
              </label>
              <Input
                id="ag-bulk-prefix"
                value={bulk.name_prefix}
                onChange={(e) => setBulk((b) => ({ ...b, name_prefix: e.target.value }))}
              />
            </div>
          </div>
          <div>
            <label htmlFor="ag-bulk-species" className="mb-1 block text-xs font-medium text-muted-foreground">
              Species
            </label>
            <select
              id="ag-bulk-species"
              value={bulk.species_id}
              onChange={(e) => setBulk((b) => ({ ...b, species_id: e.target.value }))}
              className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
            >
              <option value="">Not set</option>
              {species.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="ag-bulk-male" className="mb-1 block text-xs font-medium text-muted-foreground">
                Male count (each)
              </label>
              <Input
                id="ag-bulk-male"
                type="number"
                min={0}
                value={bulk.male_count}
                onChange={(e) => setBulk((b) => ({ ...b, male_count: e.target.value }))}
              />
            </div>
            <div>
              <label htmlFor="ag-bulk-female" className="mb-1 block text-xs font-medium text-muted-foreground">
                Female count (each)
              </label>
              <Input
                id="ag-bulk-female"
                type="number"
                min={0}
                value={bulk.female_count}
                onChange={(e) => setBulk((b) => ({ ...b, female_count: e.target.value }))}
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-1">
            <button
              onClick={() => setShowBulk(false)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium transition-colors hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              onClick={() => runBulk()}
              disabled={bulking || Number(bulk.count) < 1}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground transition-colors disabled:opacity-60"
            >
              {bulking ? "Generating…" : "Generate"}
            </button>
          </div>
        </div>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete Group">
        <p className="text-sm text-muted-foreground">
          Delete group <strong>{deleteTarget?.name}</strong>? This cannot be undone.
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setDeleteTarget(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium transition-colors hover:bg-muted/50"
          >
            Cancel
          </button>
          <button
            onClick={() => deleteTarget && remove(deleteTarget.id)}
            disabled={deleting}
            className="rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive transition-colors hover:bg-destructive/5 disabled:opacity-60"
          >
            {deleting ? "Deleting…" : "Delete"}
          </button>
        </div>
      </Modal>
    </div>
  );
}
