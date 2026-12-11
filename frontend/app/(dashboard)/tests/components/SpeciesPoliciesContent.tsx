"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2 } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { queryKeys } from "@/lib/query-keys";
import { createSpecies, getSpeciesList } from "@/lib/hr";
import {
  deleteSpecies,
  getEnabledRecordTypes,
  getSpeciesPolicies,
  upsertSpeciesPolicy,
  type SpeciesPolicy,
  type WeightUnit,
} from "@/lib/test-management";
import { AddButton, AddRow, Dash, Field, Panel, Row, Table, Td, Th, inputClass } from "./config-ui";
import { offeredKinds } from "./record-kinds";
import { EmptyState, ErrorState, TableSkeleton } from "./shared";
import { PRODUCT_NAME } from "@/lib/product";

type Patch = {
  rest_days_after_study: number | null;
  rest_days_after_routine_check: number | null;
  physical_interval_months: number | null;
  display_name: string | null;
  weight_unit: WeightUnit | null;
  not_applicable_record_types: string[];
};

/**
 * One row per species, read at a glance; the settings themselves are edited
 * in a popup. The old screen laid every species out as a strip of eight
 * inputs, which was a form nobody could scan (Nii, 2026-10-06).
 */
export function SpeciesPoliciesContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<{ id: string; name: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  // A policy's refusal shows in its popup, not on the page behind it (QA,
  // 2026-10-12).
  const [policyError, setPolicyError] = useState<string | null>(null);
  // Species could be added here but never removed (QA, 2026-10-12).
  const [removing, setRemoving] = useState<{ id: string; name: string } | null>(null);
  const removeSpecies = useMutation({
    mutationFn: (id: string) => deleteSpecies(id),
    onSuccess: () => {
      setRemoving(null);
      qc.invalidateQueries({ queryKey: queryKeys.hr.species() });
      qc.invalidateQueries({ queryKey: queryKeys.testManagement.all() });
    },
  });
  const closePolicy = () => {
    setEditing(null);
    setPolicyError(null);
  };
  const [adding, setAdding] = useState(false);
  const [newName, setNewName] = useState("");

  const species = useQuery({ queryKey: queryKeys.hr.species(), queryFn: () => getSpeciesList() });
  const policies = useQuery({ queryKey: queryKeys.testManagement.policies(), queryFn: getSpeciesPolicies });

  const save = useMutation({
    mutationFn: upsertSpeciesPolicy,
    onSuccess: () => {
      closePolicy();
      qc.invalidateQueries({ queryKey: queryKeys.testManagement.all() });
    },
    onError: (e: unknown) =>
      setPolicyError(e instanceof Error ? e.message : "That could not be saved."),
  });

  // Species are HR's shared list; adding one here writes the same row the
  // "+" on the animal form does, so nobody is sent to another module for it.
  const addSpecies = useMutation({
    mutationFn: () => createSpecies({ name: newName.trim() }),
    onSuccess: () => {
      setNewName("");
      setAdding(false);
      setError(null);
      qc.invalidateQueries({ queryKey: queryKeys.hr.species() });
    },
    onError: (e: unknown) => setError(e instanceof Error ? e.message : "That species could not be saved."),
  });

  const byId = new Map((policies.data ?? []).map((p) => [p.species_id, p] as const));
  const rows = species.data ?? [];
  const current = editing ? (byId.get(editing.id) ?? null) : null;

  return (
    <Panel
      title="Species Policies"
      hint="Per species: the name this module shows, the weight unit, rest periods and the physical exam interval."
      actions={
        <PermissionGate appId="hr_training_config" action="create">
          <AddButton label="Add species" onClick={() => setAdding((v) => !v)} open={adding} />
        </PermissionGate>
      }
    >
      {adding ? (
        <AddRow
          onSubmit={() => newName.trim() && addSpecies.mutate()}
          onCancel={() => setAdding(false)}
          pending={addSpecies.isPending}
          submitLabel="Add species"
        >
          <Field label="Species name">
            <input
              autoFocus
              type="text"
              required
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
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
      {species.isLoading || policies.isLoading ? <TableSkeleton /> : null}
      {species.isError ? <ErrorState message="The species list could not be loaded." /> : null}

      {species.data && rows.length === 0 ? (
        <EmptyState title="No species yet" detail="Use “Add species” above to create the first." />
      ) : null}

      {rows.length > 0 ? (
        <Table
          head={
            <>
              <Th>Species</Th>
              <Th className="hidden whitespace-nowrap xl:table-cell">Shown as</Th>
              <Th>Weights</Th>
              <Th className="whitespace-nowrap text-right">Rest: study · check</Th>
              <Th className="whitespace-nowrap text-right">Physical every</Th>
              <Th className="w-36 text-right">
                <span className="sr-only">Edit</span>
              </Th>
            </>
          }
        >
          {rows.map((s) => {
            const p = byId.get(s.id) ?? null;
            return (
              <Row key={s.id}>
                <Td className="font-medium text-foreground">
                  <span className="inline-flex items-center gap-2 whitespace-nowrap">
                    {s.name}
                    {p === null ? (
                      <span className="rounded-full bg-amber-500/10 px-2 py-0.5 text-xs font-normal text-amber-700 dark:text-amber-400">
                        Not set
                      </span>
                    ) : null}
                  </span>
                </Td>
                <Td className="hidden xl:table-cell">{p?.display_name || <Dash />}</Td>
                <Td>{p?.weight_unit === "grams" ? "g" : p?.weight_unit === "kilograms" ? "kg" : <Dash />}</Td>
                <Td className="whitespace-nowrap text-right tabular-nums">
                  {days(p?.rest_days_after_study)} · {days(p?.rest_days_after_routine_check)}
                </Td>
                <Td className="whitespace-nowrap text-right tabular-nums">
                  {p?.physical_interval_months != null ? `${p.physical_interval_months} mo` : <Dash />}
                </Td>
                <Td className="whitespace-nowrap text-right">
                  <button
                    type="button"
                    onClick={() => setEditing({ id: s.id, name: s.name })}
                    aria-label={`${p === null ? "Set up" : "Edit"} policy for ${s.name}`}
                    className={
                      p === null
                        ? "inline-flex items-center gap-1 whitespace-nowrap rounded-lg bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90"
                        : "inline-flex items-center gap-1 whitespace-nowrap rounded-lg px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
                    }
                  >
                    <Pencil className="size-3.5" />
                    {p === null ? "Set up" : "Edit"}
                  </button>
                  <PermissionGate appId="hr_training_config" action="delete">
                    <button
                      type="button"
                      onClick={() => {
                        removeSpecies.reset();
                        setRemoving({ id: s.id, name: s.name });
                      }}
                      aria-label={`Delete ${s.name}`}
                      title="Delete"
                      className="ml-1 rounded-lg p-1.5 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                    >
                      <Trash2 className="size-4" />
                    </button>
                  </PermissionGate>
                </Td>
              </Row>
            );
          })}
        </Table>
      ) : null}

      <ConfirmDialog
        open={removing !== null}
        title={`Delete “${removing?.name ?? ""}”?`}
        message={`It is removed from the species list everywhere in ${PRODUCT_NAME}, Training and Facility included. A species in use cannot be deleted.`}
        confirmLabel="Delete"
        destructive
        pending={removeSpecies.isPending}
        error={removeSpecies.error}
        onConfirm={() => removing && removeSpecies.mutate(removing.id)}
        onCancel={() => setRemoving(null)}
      />

      {editing ? (
        <Modal open onClose={closePolicy} title={`${editing.name} policy`} maxWidth="max-w-xl">
          <PolicyForm
            key={editing.id}
            policy={current}
            speciesName={editing.name}
            pending={save.isPending}
            serverError={policyError}
            onCancel={closePolicy}
            onSave={(patch) => save.mutate({ species_id: editing.id, ...patch })}
          />
        </Modal>
      ) : null}
    </Panel>
  );
}

function days(value: number | null | undefined) {
  return value == null ? <Dash /> : `${value} d`;
}

function PolicyForm({
  policy,
  speciesName,
  pending,
  serverError,
  onCancel,
  onSave,
}: {
  policy: SpeciesPolicy | null;
  speciesName: string;
  pending: boolean;
  serverError?: string | null;
  onCancel: () => void;
  onSave: (patch: Patch) => void;
}) {
  const asText = (value: number | null | undefined) => (value == null ? "" : String(value));
  const [displayName, setDisplayName] = useState(policy?.display_name ?? "");
  // kg unless the species is weighed in grams, and saved as kg: "kg
  // (default)" used to save nothing (QA, 2026-10-12).
  const [unit, setUnit] = useState<WeightUnit>(policy?.weight_unit ?? "kilograms");
  const [study, setStudy] = useState(asText(policy?.rest_days_after_study));
  const [routine, setRoutine] = useState(asText(policy?.rest_days_after_routine_check));
  const [months, setMonths] = useState(asText(policy?.physical_interval_months));
  // The health records this species is not given: rodents are not
  // vaccinated, for one (user feedback, 2026-11-19). Ticked means it applies.
  const was = policy?.not_applicable_record_types ?? [];
  const [notGiven, setNotGiven] = useState<string[]>(was);
  const kept = useQuery({
    queryKey: queryKeys.testManagement.enabledRecordTypes(),
    queryFn: getEnabledRecordTypes,
  });
  const recordKinds = offeredKinds(kept.data);
  const toggle = (path: string) =>
    setNotGiven((all) => (all.includes(path) ? all.filter((t) => t !== path) : [...all, path]));
  // An empty box is "unanswered" and is sent as null, not dropped — that is
  // what lets somebody clear a value they set by mistake.
  const toValue = (raw: string) => (raw === "" ? null : Number(raw));
  // Nothing to save until something differs from what was there: an empty
  // Set up used to create a policy that said nothing and turned the row's
  // Set up into Edit (QA, 2026-10-12). The server refuses one too.
  const changed =
    displayName.trim() !== (policy?.display_name ?? "") ||
    unit !== (policy?.weight_unit ?? "kilograms") ||
    study !== asText(policy?.rest_days_after_study) ||
    routine !== asText(policy?.rest_days_after_routine_check) ||
    months !== asText(policy?.physical_interval_months) ||
    [...notGiven].sort().join() !== [...was].sort().join();
  const saysSomething =
    displayName.trim() !== "" ||
    unit !== "kilograms" ||
    study !== "" ||
    routine !== "" ||
    months !== "" ||
    notGiven.length > 0;
  // The server's own rules, said under the box before the request.
  const [errors, setErrors] = useState<Record<string, string>>({});
  const check = (): Record<string, string> => {
    const found: Record<string, string> = {};
    const whole = (raw: string) => raw === "" || (Number.isInteger(Number(raw)) && Number(raw) >= 0);
    if (!whole(study)) found.study = "Rest after a study must be a whole number of days, 0 or more.";
    if (!whole(routine)) found.routine = "Rest after a routine check must be a whole number of days, 0 or more.";
    if (months !== "" && !(Number.isInteger(Number(months)) && Number(months) > 0)) {
      found.months = "Physical exam every must be a whole number of months, more than 0.";
    }
    return found;
  };
  const errorFor = (key: string) =>
    errors[key] ? (
      <span className="text-xs text-destructive" role="alert">
        {errors[key]}
      </span>
    ) : null;

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        const found = check();
        setErrors(found);
        if (Object.keys(found).length > 0) return;
        onSave({
          rest_days_after_study: toValue(study),
          rest_days_after_routine_check: toValue(routine),
          physical_interval_months: toValue(months),
          display_name: displayName.trim() || null,
          weight_unit: unit,
          not_applicable_record_types: notGiven,
        });
      }}
      className="flex flex-col gap-4"
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Shown as">
          <input
            type="text"
            value={displayName}
            placeholder={speciesName}
            onChange={(e) => setDisplayName(e.target.value)}
            className={inputClass}
          />
        </Field>
        <Field label="Weights in">
          <select value={unit} onChange={(e) => setUnit(e.target.value as WeightUnit)} className={inputClass}>
            <option value="kilograms">kg</option>
            <option value="grams">g</option>
          </select>
        </Field>
        <div className="flex flex-col gap-1">
        <Field label="Rest after a study (days)">
          <input type="number" min={0} value={study} placeholder="Not set" onChange={(e) => setStudy(e.target.value)} className={inputClass} />
        </Field>
        {errorFor("study")}
        </div>
        <div className="flex flex-col gap-1">
        <Field label="Rest after a routine check (days)">
          <input type="number" min={0} value={routine} placeholder="Not set" onChange={(e) => setRoutine(e.target.value)} className={inputClass} />
        </Field>
        {errorFor("routine")}
        </div>
        <div className="flex flex-col gap-1">
        <Field label="Physical exam every (months)">
          <input type="number" min={0} value={months} placeholder="Not set" onChange={(e) => setMonths(e.target.value)} className={inputClass} />
        </Field>
        {errorFor("months")}
        </div>
      </div>

      <fieldset>
        <legend className="mb-1.5 text-xs text-muted-foreground">Records that apply</legend>
        <div className="grid gap-x-4 gap-y-1.5 sm:grid-cols-3">
          {recordKinds.map((kind) => (
            <label key={kind.path} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={!notGiven.includes(kind.path)}
                onChange={() => toggle(kind.path)}
                className="size-4 rounded border-border"
              />
              {kind.label}
            </label>
          ))}
        </div>
      </fieldset>

      <p className="text-xs text-muted-foreground">
        A blank field stays unset. Without a rest period an animal is available the day its study closes.
        {!saysSomething ? " Enter at least one value to save a policy." : null}
      </p>

      {serverError ? (
        <div role="alert">
          <ErrorState message={serverError} />
        </div>
      ) : null}

      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-muted">
          Cancel
        </button>
        <button
          type="submit"
          disabled={pending || !changed || !saysSomething}
          className="rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground disabled:opacity-50"
        >
          Save
        </button>
      </div>
    </form>
  );
}
