"use client";

import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";

import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { listUserDirectory } from "@/lib/user-directory";
import { useAuth } from "@/context/auth-context";
import {
  birthRecords,
  bloodWork,
  cageMovements,
  dentalRecords,
  fecalTests,
  getClientOptions,
  getLocations,
  getProcedureTypes,
  createProcedureType,
  getVaccines,
  createVaccine,
  getStudyOptions,
  notableEvents,
  procedures,
  supplementations,
  tbTests,
  veterinaryTreatments,
  wormings,
  studyAssignments,
  temperatures,
  vaccinations,
  weights,
  BCS_SCORES,
  formatWeight,
  signed,
  type WeightUnit,
  type BloodWork,
  type DentalRecord,
  type StudyAssignment,
  type Temperature,
  type AnimalProcedure,
  type BirthRecord,
  type CageMovement,
  type FecalTest,
  type NotableEvent,
  type Supplementation,
  type TbTest,
  type TbReading,
  type Vaccination,
  type VeterinaryTreatment,
  type Weight,
  type Worming,
} from "@/lib/test-management";
import {
  Blank,
  DateText,
  EmptyState,
  ErrorState,
  TableSkeleton,
  todayISO,
  useFormatDate,
} from "./shared";
import { QuickCreate } from "./QuickCreate";
import { RecordGate, useRecordSource } from "./record-source";
import { SuggestInput, matching } from "./SuggestInput";

export type Kind =
  | "weights"
  | "temperatures"
  | "studies"
  | "vaccinations"
  | "dental"
  | "blood"
  | "wormings"
  | "tbTests"
  | "fecal"
  | "procedures"
  | "supplementations"
  | "vetTreatments"
  | "births"
  | "cageMovements"
  | "notableEvents";

const TODAY = todayISO;

/** The users asked for Positive / Negative in place of Odoo's Normal / Abnormal. */
const FECAL_RESULT_LABELS: Record<string, string> = {
  positive: "Positive",
  negative: "Negative",
};

const SUBSTANCE_LABELS: Record<string, string> = {
  test_article: "Test article",
  controlled: "Controlled substance",
  veterinary: "Veterinary medicine",
};

/**
 * Every record tab except Physical and Comments. They differ only in their
 * columns and their add-form, so they share one component rather than a dozen
 * near-copies that drift apart. Physical exams have a review step and a nested
 * finding list, and Comments is the chatter thread, so those two have their own.
 */
export function RecordsTab({
  testSystemId,
  kind,
  summary,
  draft,
  weightUnit = "kilograms",
  birthDate,
  currentLocation,
}: {
  testSystemId: string;
  kind: Kind;
  /** A figure Odoo showed with this tab — highest pain beside Study Records,
   *  current weight beside Weight — so it is where the staff look for it. */
  summary?: React.ReactNode;
  /** How this animal's species shows weights; the popup defaults to it. */
  weightUnit?: WeightUnit;
  /** Lines for an animal that does not exist yet. Odoo's form let you add
   *  weight lines before the first save and wrote them with the animal; the
   *  create page does the same by holding them here and posting them after
   *  the animal is created. Nothing is fetched or written in this mode. */
  draft?: DraftLines;
  /** The animal's date of birth: no line can be dated before it (QA,
   *  2026-10-12). The pickers grey earlier days out and the form says why. */
  birthDate?: string | null;
  /** Where the animal is housed: a cage movement starts there. */
  currentLocation?: string | null;
}) {
  const spec = SPECS[kind];
  const qc = useQueryClient();
  // The animal's page here, or Veterinary Care (record-source.tsx).
  const source = useRecordSource();
  const api = source.api ?? spec.api;
  const listKey = source.queryKey ?? queryKeys.testManagement.records(testSystemId, kind);
  // Names for a vaccination held on the create page, which has only ids.
  const holdsVaccinations = Boolean(draft) && kind === "vaccinations";
  const heldVaccines = useQuery({
    queryKey: queryKeys.testManagement.vaccines(false),
    queryFn: () => getVaccines(false),
    enabled: holdsVaccinations,
  });
  const heldUsers = useQuery({
    queryKey: ["users", "directory", "active"],
    queryFn: () => listUserDirectory({ activeOnly: true }),
    enabled: holdsVaccinations,
  });
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<Record<string, unknown> | null>(null);
  const [deleting, setDeleting] = useState<Record<string, unknown> | null>(null);
  // Shown inside the popup that caused it. It used to land on the page behind
  // the popup, where nobody could see it, and stay there after it closed
  // (QA, 2026-10-12).
  const [formError, setFormError] = useState<string | null>(null);
  // Save & New keeps the popup open for the next line — a technician weighing
  // a rack of animals should not reopen it twelve times. A ref, not state:
  // the mutation reads it on success, after the render that set it.
  const keepOpen = useRef(false);

  const close = () => {
    setAdding(false);
    setEditing(null);
    setFormError(null);
  };

  const invalidate = () => {
    if (draft) return;
    qc.invalidateQueries({ queryKey: listKey });
    qc.invalidateQueries({
      queryKey: queryKeys.testManagement.records(testSystemId, kind),
    });
    source.onChanged?.();
    // The header figures (current weight, times dosed, next due) are derived
    // from these rows, so the animal has to be refetched too.
    qc.invalidateQueries({
      queryKey: queryKeys.testManagement.detail(testSystemId),
    });
  };

  const { data, isLoading, isError } = useQuery({
    queryKey: listKey,
    queryFn: () => api.list(testSystemId) as Promise<Record<string, unknown>[]>,
    enabled: !draft,
  });

  const create = useMutation({
    mutationFn: async (body: Record<string, unknown>) => {
      if (draft) {
        draft.onAdd(body);
        return body;
      }
      return api.create(testSystemId, body);
    },
    onSuccess: () => {
      if (!keepOpen.current) close();
      else setFormError(null);
      invalidate();
    },
    onError: (e: unknown) =>
      setFormError(e instanceof Error ? e.message : "That could not be saved."),
  });

  /*
    Fixing a row that was typed wrong, which the users asked for (the users'
    update list, 2026-09-14). Anyone with `update` may edit; deleting is Admin's.
    The server posts what changed to the animal's thread, so a corrected
    weighing no longer looks like one typed right the first time. A line held
    on the create page is fixed or dropped the same way before it is saved.
  */
  const update = useMutation({
    mutationFn: async ({ row, body }: { row: Record<string, unknown>; body: Record<string, unknown> }) => {
      if (draft) {
        draft.onUpdate(Number(row.__index), body);
        return body;
      }
      return api.update(testSystemId, String(row.id), body);
    },
    onSuccess: () => {
      close();
      invalidate();
    },
    onError: (e: unknown) =>
      setFormError(e instanceof Error ? e.message : "That could not be saved."),
  });
  const remove = useMutation({
    mutationFn: async (row: Record<string, unknown>) => {
      if (draft) {
        draft.onRemove(Number(row.__index));
        return;
      }
      return api.remove(testSystemId, String(row.id));
    },
    onSuccess: () => {
      setDeleting(null);
      invalidate();
    },
  });

  // A draft row is the form's own values, so a column that reads a nested
  // reference (recorded by, sponsor) shows blank until the animal is saved,
  // and the weight column reads the value as typed.
  const rows: Record<string, unknown>[] = draft
    ? draft.rows.map((r, i) => ({
        ...r,
        __index: i,
        // A held vaccination carries ids; its columns read names.
        ...(kind === "vaccinations"
          ? {
              vaccine: named(heldVaccines.data, r.vaccine_id, (v) => v.name),
              administered_by: named(heldUsers.data, r.administered_by_id, (u) => u.full_name || u.email),
            }
          : {}),
        value_entered: r.value,
        unit_entered: r.unit,
        // The columns read grams, as a saved row carries them.
        grams:
          r.value === undefined || r.value === ""
            ? null
            : String(r.unit === "grams" ? Number(r.value) : Number(r.value) * 1000),
      }))
    : (data ?? []);

  const fields =
    kind === "weights"
      ? spec.fields.map((f) => (f.name === "unit" ? { ...f, defaultValue: weightUnit } : f))
      : kind === "cageMovements"
        ? spec.fields.map((f) =>
            f.name === "move_from" ? { ...f, defaultValue: currentLocation || "No location yet" } : f,
          )
        : spec.fields;

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h2 className="text-sm font-medium text-foreground">{spec.title}</h2>
          {summary ? <span className="text-xs text-muted-foreground">{summary}</span> : null}
        </div>
        <RecordGate action="create">
          <button
            type="button"
            onClick={() => {
              setFormError(null);
              setAdding(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-primary px-2.5 py-1 text-sm font-medium text-primary hover:bg-primary/10"
          >
            <Plus className="size-4" />
            Add New Line
          </button>
        </RecordGate>
      </div>

      <Modal
        open={adding || editing !== null}
        onClose={close}
        title={editing ? `Edit ${spec.label}` : spec.addLabel}
        maxWidth="max-w-2xl"
      >
        <RecordForm
          // A new key per row, so the form starts from that row's values
          // rather than keeping the last one's.
          // ...and a fresh start if the species' unit arrives after the popup
          // opened, so a marmoset's first weighing is never taken as kilograms.
          key={editing ? String(editing.id ?? `draft-${String(editing.__index)}`) : `new-${weightUnit}`}
          fields={fields}
          pending={create.isPending || update.isPending}
          submitLabel="Save"
          initial={editing ? (spec.toForm ?? defaultToForm)(editing, fields) : undefined}
          onSubmit={(values, another) => {
            if (editing) {
              update.mutate({ row: editing, body: values });
            } else {
              keepOpen.current = Boolean(another);
              create.mutate(values);
            }
          }}
          // Save & New only when adding: an edit is one row.
          allowAnother={!editing && !draft}
          rows={rows}
          birthDate={birthDate}
          serverError={formError}
        />
      </Modal>

      <ConfirmDialog
        open={deleting !== null}
        title={`Delete this ${spec.label.toLowerCase()}?`}
        message={
          draft
            ? "It is taken off the lines waiting to be saved with the animal."
            : "It will be removed from the animal's record. What it said is kept on the animal's thread."
        }
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => deleting && remove.mutate(deleting)}
        onCancel={() => {
          remove.reset();
          setDeleting(null);
        }}
      />

      {isLoading ? <TableSkeleton rows={3} /> : null}
      {isError ? <ErrorState message="Those records could not be loaded." /> : null}

      {(draft || data) && rows.length === 0 ? (
        <EmptyState
          title={spec.emptyTitle}
          detail={draft ? "Lines added here are saved with the animal." : spec.emptyDetail}
        />
      ) : null}

      {rows.length > 0 ? (
        <div className="overflow-x-auto rounded-xl border border-border">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40 text-left text-xs uppercase tracking-wide text-muted-foreground">
                {spec.columns.map((c) => (
                  <th
                    key={c.label}
                    className={cn("px-3 py-2 font-medium", c.align === "center" && "text-center")}
                  >
                    {c.label}
                  </th>
                ))}
                <th className="px-3 py-2" aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr
                  key={String(row.id ?? index)}
                  className="border-b border-border last:border-0"
                >
                  {spec.columns.map((c) => (
                    <td
                      key={c.label}
                      className={cn("px-3 py-2", c.align === "center" && "text-center tabular-nums")}
                    >
                      {c.render(row)}
                    </td>
                  ))}
                  <td className="px-3 py-2">
                    <span className="flex justify-end gap-1">
                      {/* A held line is the creator's to fix or drop; a saved
                          one is edited with `update` and deleted by an Admin. */}
                      <RecordGate action={draft ? "create" : "update"}>
                        <button
                          type="button"
                          onClick={() => {
                            setFormError(null);
                            setEditing(row);
                          }}
                          aria-label={`Edit ${spec.label.toLowerCase()}`}
                          title="Edit"
                          className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                        >
                          <Pencil className="size-4" />
                        </button>
                      </RecordGate>
                      <RecordGate action={draft ? "create" : "delete"}>
                        <button
                          type="button"
                          onClick={() => setDeleting(row)}
                          aria-label={`Delete ${spec.label.toLowerCase()}`}
                          title="Delete"
                          className="rounded-md p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                        >
                          <Trash2 className="size-4" />
                        </button>
                      </RecordGate>
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}

/** `{ id, name }` for an id held in a draft line, from an already-loaded list. */
function named<T extends { id: string }>(
  list: T[] | undefined,
  id: unknown,
  nameOf: (item: T) => string,
): { id: string; name: string } | null {
  const found = (list ?? []).find((item) => item.id === id);
  return found ? { id: found.id, name: nameOf(found) } : null;
}

/** Lines held on the create page until the animal exists. */
export type DraftLines = {
  rows: Record<string, unknown>[];
  onAdd: (body: Record<string, unknown>) => void;
  /** Replace or drop a held line, by its place in `rows`. */
  onUpdate: (index: number, body: Record<string, unknown>) => void;
  onRemove: (index: number) => void;
};

/** Post one held line to its endpoint, once the animal exists. */
export function createRecordOf(kind: Kind, testSystemId: string, body: Record<string, unknown>) {
  return SPECS[kind].api.create(testSystemId, body);
}

// ── The add form ──────────────────────────────────────────────────────────────

type Field = {
  name: string;
  /** A function when the label follows another field — Weight reads "Weight
   *  (grams)" once In grams is ticked, as Odoo's popup did. */
  label: string | ((values: Record<string, string>) => string);
  /** Show this field only when the form already says so. Odoo expresses the
   *  same thing as `attrs="{'invisible': [('substance_type','!=','ts')]}"` —
   *  a substance name is a question that only makes sense once somebody has
   *  said which kind of substance it was. */
  showWhen?: (values: Record<string, string>) => boolean;
  placeholder?: string;
  /** Options fetched rather than hard-coded. Only the lists a record form
   *  actually picks from live here; anything bigger belongs on a screen of its
   *  own rather than in a dropdown. */
  optionsFrom?: "partners" | "locations" | "users" | "procedureTypes" | "vaccines";
  /** For a text field: earlier answers offered as suggestions — "a drop
   *  down or type in section", in the users' words. */
  suggestFrom?: (rows: Record<string, unknown>[]) => string[];
  /** For a text field: Projects' studies offered as you type, by number
   *  or title; picking one fills its number (its title when it has none). */
  suggestStudies?: boolean;
  /** For a checkbox: what it sends when ticked and when not. Without these it
   *  sends true / false. */
  onValue?: string;
  offValue?: string;
  /** For a users picker: start on the person filling the form. */
  defaultToCurrentUser?: boolean;
  /** Spans both columns in the modal — for a description or a long note. */
  wide?: boolean;
  // "boolean" renders as a select but sends a real boolean — relying on the
  // backend to coerce the strings "true"/"false" works and is not obvious to
  // the next reader.
  type: "date" | "number" | "text" | "select" | "boolean" | "checkbox" | "tbReadings";
  required?: boolean;
  /** A number that must be above 0, as the server requires. */
  positive?: boolean;
  /** A number that may be 0 but not below. */
  nonNegative?: boolean;
  /** A date that is not about the animal (a medication's expiry), so not
   *  limited by its date of birth. */
  anyDate?: boolean;
  /** Emptied while editing, it is sent as null so the saved value is
   *  cleared; otherwise an empty field is left out and nothing changes. */
  clearable?: boolean;
  /** A date that cannot be earlier than another field's. */
  notBefore?: { field: string; message: string };
  options?: { value: string; label: string }[];
  defaultValue?: string;
  /** Shown, never typed and never sent: a saved row's value is read by
   *  `fromRow`, a new one's is `defaultValue`. */
  readOnly?: boolean;
  fromRow?: (row: Record<string, unknown>) => string;
};

/** A saved row, as the form's string values. Fields named `x_id` read the
 *  linked record's id when the row carries it as `x: { id }`. */
function defaultToForm(row: Record<string, unknown>, fields: Field[]): Record<string, string> {
  const values = Object.fromEntries(
    fields.map((f) => {
      if (f.fromRow) return [f.name, f.fromRow(row)];
      let v = row[f.name];
      if (v === undefined && f.name.endsWith("_id")) {
        v = (row[f.name.slice(0, -3)] as { id?: string } | null | undefined)?.id;
      }
      return [f.name, v === null || v === undefined ? "" : String(v)];
    }),
  );
  // The linked record's name beside its id, for a picker whose list no
  // longer offers it (a vaccine since deactivated).
  for (const f of fields) {
    if (!f.name.endsWith("_id")) continue;
    const linked = row[f.name.slice(0, -3)] as { name?: string } | null | undefined;
    if (linked?.name) values[`${f.name}__label`] = linked.name;
  }
  return values;
}

function RecordForm({
  fields,
  pending,
  submitLabel,
  onSubmit,
  initial,
  allowAnother,
  rows = [],
  birthDate,
  serverError,
}: {
  fields: Field[];
  pending: boolean;
  submitLabel: string;
  /** `another` is Save & New: the caller keeps the popup open. */
  onSubmit: (values: Record<string, unknown>, another?: boolean) => void;
  /** Prefills the form when editing an existing row. */
  initial?: Record<string, string>;
  /** Offer Save & New. */
  allowAnother?: boolean;
  /** The tab's existing rows, for fields that suggest earlier answers. */
  rows?: Record<string, unknown>[];
  /** No date of the animal's can be earlier. */
  birthDate?: string | null;
  /** What the server said, shown in the popup above its buttons. */
  serverError?: string | null;
}) {
  const { state: auth } = useAuth();
  const showDate = useFormatDate();
  // Per field, under the field, in the form's own words: the same rules the
  // server applies, caught before the request (QA, 2026-10-12: "Input should
  // be greater than 0" appeared behind the popup, naming no field).
  const [errors, setErrors] = useState<Record<string, string>>({});
  const me = auth.status === "authenticated" ? auth.user.id : "";
  const blank = () =>
    Object.fromEntries(
      fields.map((f) => [
        f.name,
        initial?.[f.name] ?? (f.defaultToCurrentUser ? me : undefined) ?? f.defaultValue ?? "",
      ]),
    );
  const [values, setValues] = useState<Record<string, string>>(blank);
  // The one field that is not a string: the TB readings, kept as rows.
  const [readings, setReadings] = useState<TbReading[]>(() =>
    initial?.__readings ? (JSON.parse(initial.__readings) as TbReading[]) : [],
  );
  // A ref, not state: the Save & New click and the submit it triggers land in
  // the same tick, before a re-render could carry the flag across.
  const another = useRef(false);

  const needsPartners = fields.some((f) => f.optionsFrom === "partners");
  // Every active contact, from this module's own list: the Contacts app's
  // list needs a Contacts role, and without one the Client picker was empty.
  const { data: partners } = useQuery({
    queryKey: queryKeys.testManagement.clientOptions(),
    queryFn: getClientOptions,
    enabled: needsPartners,
  });

  const needsLocations = fields.some((f) => f.optionsFrom === "locations");
  const { data: locations } = useQuery({
    queryKey: queryKeys.testManagement.locations(false),
    queryFn: () => getLocations(false),
    enabled: needsLocations,
  });

  const needsProcedureTypes = fields.some((f) => f.optionsFrom === "procedureTypes");
  const { data: procedureTypes } = useQuery({
    queryKey: queryKeys.testManagement.procedureTypes(false),
    queryFn: () => getProcedureTypes(false),
    enabled: needsProcedureTypes,
  });

  const needsVaccines = fields.some((f) => f.optionsFrom === "vaccines");
  const { data: vaccineList } = useQuery({
    queryKey: queryKeys.testManagement.vaccines(false),
    queryFn: () => getVaccines(false),
    enabled: needsVaccines,
  });

  const needsStudies = fields.some((f) => f.suggestStudies);
  const { data: studyOptions } = useQuery({
    queryKey: queryKeys.testManagement.studyOptions(),
    queryFn: getStudyOptions,
    enabled: needsStudies,
  });
  const needsUsers = fields.some((f) => f.optionsFrom === "users");
  const { data: users } = useQuery({
    queryKey: ["users", "directory", "active"],
    queryFn: () => listUserDirectory({ activeOnly: true }),
    enabled: needsUsers,
  });


  const optionsFor = (field: Field) => {
    if (field.optionsFrom === "partners") {
      return (partners ?? []).map((p) => ({ value: p.id, label: p.name }));
    }
    if (field.optionsFrom === "locations") {
      return (locations ?? []).map((l) => ({ value: l.id, label: l.name }));
    }
    if (field.optionsFrom === "procedureTypes") {
      return (procedureTypes ?? []).map((p) => ({ value: p.id, label: p.name }));
    }
    if (field.optionsFrom === "vaccines") {
      const options = (vaccineList ?? []).map((v) => ({ value: v.id, label: v.name }));
      // A row being edited keeps a vaccine that has since been deactivated.
      const held = initial?.[field.name];
      const heldName = initial?.[`${field.name}__label`];
      if (held && heldName && !options.some((o) => o.value === held)) {
        options.push({ value: held, label: heldName });
      }
      return options;
    }
    if (field.optionsFrom === "users") {
      return (users ?? []).map((u) => ({ value: u.id, label: u.full_name || u.email }));
    }
    return field.options ?? [];
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        const found: Record<string, string> = {};
        for (const field of fields) {
          if (field.showWhen && !field.showWhen(values)) continue;
          if (field.readOnly) continue;
          const raw = values[field.name];
          // The browser's own checks are off (noValidate): its bubble names no
          // rule, and it would block the messages below from ever showing.
          if ((raw === "" || raw === undefined) && field.required && field.type !== "checkbox") {
            found[field.name] = "Required.";
            continue;
          }
          if (raw === "" || raw === undefined) continue;
          const name = typeof field.label === "function" ? field.label(values) : field.label;
          if (field.type === "number" && field.positive && !(Number(raw) > 0)) {
            found[field.name] = `${name} must be greater than 0.`;
          } else if (field.type === "number" && field.nonNegative && Number(raw) < 0) {
            found[field.name] = `${name} cannot be below 0.`;
          } else if (field.type === "date" && !field.anyDate && birthDate && raw < birthDate) {
            found[field.name] = `The date is before the date of birth, ${showDate(birthDate)}.`;
          } else if (
            field.type === "date" &&
            field.notBefore &&
            values[field.notBefore.field] &&
            raw < values[field.notBefore.field]
          ) {
            found[field.name] = field.notBefore.message;
          }
        }
        setErrors(found);
        if (Object.keys(found).length > 0) return;
        const payload: Record<string, unknown> = {};
        for (const field of fields) {
          // A field the form has hidden again does not send what it used to
          // hold — picking "Controlled substance", typing a name, then
          // switching to "Test article" must not file the name under the new
          // type.
          if (field.showWhen && !field.showWhen(values)) continue;
          if (field.readOnly) continue;
          const raw = values[field.name];
          // An omitted optional field is left out entirely rather than sent as
          // "", so the backend's exclude_unset can tell "not answered" from
          // "cleared".
          if (raw === "" || raw === undefined) {
            if (field.clearable && initial && initial[field.name]) payload[field.name] = null;
            continue;
          }
          if (field.type === "tbReadings") continue;
          if (field.type === "number") payload[field.name] = Number(raw);
          else if (field.type === "boolean") payload[field.name] = raw === "true";
          else if (field.type === "checkbox" && field.onValue === undefined)
            payload[field.name] = raw === "true";
          else payload[field.name] = raw;
        }
        if (fields.some((f) => f.type === "tbReadings")) {
          payload.readings = readings.filter((r) => r.observation || r.grading);
        }
        onSubmit(payload, another.current);
        if (another.current) {
          setValues(blank());
          setReadings([]);
        }
      }}
      noValidate
      className="grid gap-3 sm:grid-cols-2"
    >
      {fields
        .filter((field) => !field.showWhen || field.showWhen(values))
        .map((field) => {
        // A <label> labels its first button, so the readings editor (which
        // holds buttons of its own) sits in a plain div with a heading.
        const Wrapper = field.type === "tbReadings" ? "div" : "label";
        const label =
          (typeof field.label === "function" ? field.label(values) : field.label) +
          (field.required && field.type !== "checkbox" ? " *" : "");
        const fieldError = errors[field.name] ? (
          <span className="text-xs text-destructive" role="alert">
            {errors[field.name]}
          </span>
        ) : null;
        if (field.type === "checkbox") {
          const on = field.onValue ?? "true";
          const off = field.offValue ?? "false";
          return (
            <label
              key={field.name}
              className={cn(
                "flex items-center gap-2 self-end py-1.5 text-sm",
                field.wide && "sm:col-span-2",
              )}
            >
              <input
                type="checkbox"
                checked={values[field.name] === on}
                onChange={(e) =>
                  setValues((v) => ({ ...v, [field.name]: e.target.checked ? on : off }))
                }
                className="size-4 rounded border-border"
              />
              {label}
            </label>
          );
        }
        const suggestions = field.suggestFrom ? field.suggestFrom(rows) : null;
        if (field.suggestStudies) {
          const studies = (studyOptions ?? []).map((o) => ({
            value: o.study_number || o.title,
            label: o.label,
          }));
          return (
            <div key={field.name} className={cn("flex flex-col gap-1", field.wide && "sm:col-span-2")}>
            <label className="flex flex-col gap-1 text-xs">
              <span className="text-muted-foreground">{label}</span>
              <SuggestInput
                value={values[field.name]}
                onChange={(v) => setValues((cur) => ({ ...cur, [field.name]: v }))}
                suggestions={matching(studies, values[field.name])}
                required={field.required}
                placeholder={field.placeholder}
                className="rounded-lg border border-border bg-background px-2 py-1.5 text-sm"
              />
            </label>
            {fieldError}
            </div>
          );
        }
        return (
        <div key={field.name} className={cn("flex flex-col gap-1", field.wide && "sm:col-span-2")}>
        <Wrapper className="flex flex-col gap-1 text-xs">
          <span className="text-muted-foreground">{label}</span>
          {field.type === "tbReadings" ? (
            <TbReadingsEditor value={readings} onChange={setReadings} />
          ) : field.type === "select" || field.type === "boolean" ? (
            <span className="flex items-center gap-2">
            <select
              value={values[field.name]}
              required={field.required || field.type === "boolean"}
              onChange={(e) => {
                const next = e.target.value;
                setValues((v) => ({ ...v, [field.name]: next }));
                // As the text inputs do: "Required." stayed under Move To
                // after a location was picked (QA, 2026-10-12).
                setErrors((cur) => {
                  const rest = { ...cur };
                  delete rest[field.name];
                  return rest;
                });
              }}
              className={cn(
                "min-w-0 flex-1 rounded-lg border bg-background px-2 py-1.5 text-sm",
                errors[field.name] ? "border-destructive" : "border-border",
              )}
            >
              <option value="">—</option>
              {optionsFor(field).map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            {field.optionsFrom === "vaccines" ? (
              <QuickCreate
                label="vaccine"
                appId="test_management"
                action="create"
                create={(name) => createVaccine({ name })}
                invalidate={[queryKeys.testManagement.vaccines(false)]}
                onCreated={(id) => setValues((v) => ({ ...v, [field.name]: id }))}
              />
            ) : null}
            {field.optionsFrom === "procedureTypes" ? (
              <QuickCreate
                label="procedure type"
                appId="test_management"
                action="create"
                create={(name) => createProcedureType({ name })}
                invalidate={[queryKeys.testManagement.procedureTypes(false)]}
                onCreated={(id) => setValues((v) => ({ ...v, [field.name]: id }))}
              />
            ) : null}
            </span>
          ) : (
            <>
              {field.readOnly ? (
                <input
                  type="text"
                  value={values[field.name]}
                  readOnly
                  className="rounded-lg border border-border bg-muted px-2 py-1.5 text-sm text-muted-foreground"
                />
              ) : (
              <input
                type={field.type}
                step={field.type === "number" ? "any" : undefined}
                min={
                  field.type === "date" && !field.anyDate && birthDate
                    ? birthDate
                    : field.type === "number" && (field.positive || field.nonNegative)
                      ? 0
                      : undefined
                }
                value={values[field.name]}
                required={field.required}
                placeholder={field.placeholder}
                list={suggestions ? `${field.name}-suggestions` : undefined}
                onChange={(e) => {
                  const next = e.target.value;
                  setValues((v) => ({ ...v, [field.name]: next }));
                  setErrors((cur) => {
                    const next = { ...cur };
                    delete next[field.name];
                    return next;
                  });
                }}
                className={cn(
                  "rounded-lg border bg-background px-2 py-1.5 text-sm",
                  errors[field.name] ? "border-destructive" : "border-border",
                )}
              />
              )}
              {suggestions ? (
                <datalist id={`${field.name}-suggestions`}>
                  {[...new Set(suggestions)].map((v) => (
                    <option key={v} value={v} />
                  ))}
                </datalist>
              ) : null}
            </>
          )}
        </Wrapper>
        {fieldError}
        </div>
        );
      })}
      {serverError ? (
        <div className="sm:col-span-2" role="alert">
          <ErrorState message={serverError} />
        </div>
      ) : null}
      <div className="sm:col-span-2 flex justify-end gap-2 pt-1">
        {allowAnother ? (
          <button
            type="submit"
            disabled={pending}
            onClick={() => (another.current = true)}
            className="rounded-lg border border-border px-4 py-2 text-sm font-medium hover:bg-muted disabled:opacity-50"
          >
            Save &amp; New
          </button>
        ) : null}
        <button
          type="submit"
          disabled={pending}
          onClick={() => (another.current = false)}
          className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground disabled:opacity-50"
        >
          {pending ? "Saving…" : submitLabel}
        </button>
      </div>
    </form>
  );
}

// ── Per-kind specification ────────────────────────────────────────────────────

type Column = {
  label: string;
  render: (row: Record<string, unknown>) => React.ReactNode;
  /** Centred columns are the ones the users asked to be able to read at a
   *  glance — the weight changes. */
  align?: "center";
};

type Spec = {
  title: string;
  /** The record, singular, as the popup titles and buttons name it. */
  label: string;
  addLabel: string;
  emptyTitle: string;
  emptyDetail: string;
  api: {
    list: (id: string) => Promise<unknown>;
    create: (id: string, body: unknown) => Promise<unknown>;
    update: (id: string, rowId: string, body: unknown) => Promise<unknown>;
    remove: (id: string, rowId: string) => Promise<void>;
  };
  columns: Column[];
  fields: Field[];
  /** A saved row as form values, where the response names things differently
   *  from the request (a weight is stored in grams and shown as typed). */
  toForm?: (row: Record<string, unknown>, fields: Field[]) => Record<string, string>;
};

/**
 * Observation · Grading lines at 24, 48 and 72 hours, as the live TB form
 * takes them (evidence/live-screenshots/05): each hour is a small table with
 * "Add a line". The test IS the sequence of readings, and one text box per
 * hour lost which grading went with which observation.
 */
function TbReadingsEditor({
  value,
  onChange,
}: {
  value: TbReading[];
  onChange: (next: TbReading[]) => void;
}) {
  const hours = [24, 48, 72] as const;
  const at = (h: number) => value.map((r, i) => [r, i] as const).filter(([r]) => r.hours === h);
  const set = (i: number, patch: Partial<TbReading>) =>
    onChange(value.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="flex flex-col gap-3">
      {hours.map((h) => (
        <div key={h} className="rounded-lg border border-border">
          <div className="flex items-center justify-between border-b border-border bg-muted/40 px-2 py-1">
            <span className="text-xs font-medium">{h} Hour Results</span>
            <button
              type="button"
              onClick={() => onChange([...value, { hours: h, observation: "", grading: "" }])}
              className="text-xs text-primary hover:underline"
            >
              Add a line
            </button>
          </div>
          {at(h).length === 0 ? (
            <p className="px-2 py-1.5 text-xs text-muted-foreground">No readings yet.</p>
          ) : (
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-muted-foreground">
                  <th className="px-2 py-1 font-medium">Observation</th>
                  <th className="px-2 py-1 font-medium">Grading</th>
                  <th className="w-8" />
                </tr>
              </thead>
              <tbody>
                {at(h).map(([r, i]) => (
                  <tr key={i}>
                    <td className="px-2 py-1">
                      <input
                        aria-label={`${h} hour observation`}
                        value={r.observation ?? ""}
                        onChange={(e) => set(i, { observation: e.target.value })}
                        className="w-full rounded border border-border bg-background px-2 py-1"
                      />
                    </td>
                    <td className="px-2 py-1">
                      <input
                        aria-label={`${h} hour grading`}
                        value={r.grading ?? ""}
                        onChange={(e) => set(i, { grading: e.target.value })}
                        className="w-full rounded border border-border bg-background px-2 py-1"
                      />
                    </td>
                    <td className="px-1 py-1 text-right">
                      <button
                        type="button"
                        aria-label={`Remove ${h} hour reading`}
                        onClick={() => onChange(value.filter((_, j) => j !== i))}
                        className="text-muted-foreground hover:text-destructive"
                      >
                        ×
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      ))}
    </div>
  );
}

/** A reading time's lines, for the table: "No reaction · 0; Slight swelling · 1". */
function readingsAt(row: TbTest, hours: number): React.ReactNode {
  const lines = (row.readings ?? []).filter((r) => r.hours === hours);
  if (lines.length === 0) return <Blank />;
  return lines
    .map((r) => [r.observation, r.grading].filter(Boolean).join(" · "))
    .join("; ");
}

/** A weight change, signed and coloured: green up, red down, plain when
 *  nothing changed, blank on the earliest weighing. */
function Change({ value, suffix, decimals }: { value: string | null; suffix: string; decimals: number }) {
  if (value === null) return <Blank />;
  const n = Number(value);
  return (
    <span
      className={cn(
        "font-medium",
        n > 0 && "text-emerald-700 dark:text-emerald-400",
        n < 0 && "text-red-700 dark:text-red-400",
      )}
    >
      {signed(value, suffix, decimals)}
    </span>
  );
}

const text = (value: unknown): React.ReactNode =>
  value === null || value === undefined || value === "" ? <Blank /> : String(value);

const date = (value: string | null | undefined): React.ReactNode => <DateText value={value} />;

const durationText = (count: number | null | undefined, unit: string | null | undefined) =>
  count && unit ? `${count} ${unit}` : <Blank />;

const UNIT_OPTIONS = [
  { value: "days", label: "Days" },
  { value: "weeks", label: "Weeks" },
  { value: "months", label: "Months" },
  { value: "years", label: "Years" },
];

/*
  Each tab collects exactly the fields Nii listed (2026-10-09), in that order,
  and its table shows the same fields, date first. Fields that are no longer asked for keep
  their columns in the database, so nothing recorded earlier is lost.
*/
const SPECS: Record<Kind, Spec> = {
  weights: {
    title: "Weights",
    label: "Weight",
    addLabel: "Create Weight",
    emptyTitle: "No weighings",
    emptyDetail: "Nobody has put this animal on a scale yet.",
    api: weights,
    toForm: (row, fields) => ({
      ...defaultToForm(row, fields),
      value: String(row.value_entered ?? ""),
      unit: String(row.unit_entered ?? "kilograms"),
    }),
    // In grams, with the change against the previous weighing in grams and as
    // a percentage — green up, red down — as the users asked.
    columns: [
      { label: "Date", render: (r) => date((r as unknown as Weight).weighed_on) },
      {
        label: "Weight (g)",
        render: (r) => formatWeight((r as unknown as Weight).grams, "grams").replace(/ g$/, ""),
      },
      {
        label: "Change (g)",
        align: "center",
        render: (r) => <Change value={(r as unknown as Weight).change_grams} suffix=" g" decimals={1} />,
      },
      {
        label: "Change %",
        align: "center",
        render: (r) => <Change value={(r as unknown as Weight).change_percent} suffix="%" decimals={2} />,
      },
      // BCS beside the weight it was scored with (the users' update list).
      { label: "BCS", align: "center", render: (r) => text((r as unknown as Weight).bcs_score) },
      { label: "Scale Asset Number", render: (r) => text((r as unknown as Weight).scale_reference) },
      { label: "Comment", render: (r) => text((r as unknown as Weight).comment) },
      // Far right, where the users asked for it.
      { label: "Performed By", render: (r) => text((r as unknown as Weight).recorded_by?.name) },
    ],
    fields: [
      {
        // Odoo's "In grams" toggle. Ticked by default for a species weighed in
        // grams (the caller overrides the default per animal).
        name: "unit",
        label: "In grams",
        type: "checkbox",
        onValue: "grams",
        offValue: "kilograms",
        defaultValue: "kilograms",
      },
      {
        name: "value",
        label: (v) => (v.unit === "grams" ? "Weight (grams)" : "Weight (kg)"),
        type: "number",
        required: true,
        positive: true,
      },
      { name: "weighed_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      // Under Date, as the users asked (the users' update list).
      {
        name: "bcs_score",
        label: "BCS Score",
        type: "select",
        options: BCS_SCORES.map((v) => ({ value: v, label: v })),
      },
      {
        name: "recorded_by_id",
        label: "Performed By",
        type: "select",
        optionsFrom: "users",
        defaultToCurrentUser: true,
      },
      { name: "scale_reference", label: "Scale(s) Asset Number Used", type: "text" },
      { name: "comment", label: "Comment", type: "text", wide: true },
    ],
  },
  temperatures: {
    title: "Body temperature",
    label: "Body Temperature",
    addLabel: "Create Body Temperature",
    emptyTitle: "No temperatures",
    emptyDetail: "No readings recorded for this animal.",
    api: temperatures,
    columns: [
      { label: "Date", render: (r) => date((r as unknown as Temperature).taken_on) },
      { label: "Body Temp (degrees)", render: (r) => text((r as unknown as Temperature).degrees_c) },
      { label: "Performed By", render: (r) => text((r as unknown as Temperature).recorded_by?.name) },
      {
        label: "Thermometer Asset Number",
        render: (r) => text((r as unknown as Temperature).device_reference),
      },
      { label: "Comment", render: (r) => text((r as unknown as Temperature).comment) },
    ],
    fields: [
      { name: "degrees_c", label: "Body Temp (degrees)", type: "number", required: true },
      { name: "taken_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      {
        name: "recorded_by_id",
        label: "Performed By",
        type: "select",
        optionsFrom: "users",
        defaultToCurrentUser: true,
      },
      { name: "device_reference", label: "Thermometer Asset Number Used", type: "text" },
      { name: "comment", label: "Comment", type: "text", wide: true },
    ],
  },
  studies: {
    title: "Study history",
    label: "Study Record",
    addLabel: "Create Study Record",
    emptyTitle: "Never been on a study",
    emptyDetail: "This animal is available and has no dosing history.",
    api: studyAssignments,
    columns: [
      {
        label: "Name of the Study Date",
        render: (r) => text((r as unknown as StudyAssignment).study_number),
      },
      {
        label: "Routine Health Check",
        render: (r) => ((r as unknown as StudyAssignment).is_routine_check ? "Yes" : <Blank />),
      },
      {
        label: "Substance type",
        render: (r) => {
          const type = (r as unknown as StudyAssignment).substance_type;
          return type ? SUBSTANCE_LABELS[type] : <Blank />;
        },
      },
      { label: "Dose route", render: (r) => text((r as unknown as StudyAssignment).dose_route) },
      { label: "Client", render: (r) => text((r as unknown as StudyAssignment).sponsor?.name) },
      {
        label: "Date of Initiation",
        render: (r) => date((r as unknown as StudyAssignment).initiated_on),
      },
      {
        label: "Date of Study Close",
        render: (r) => date((r as unknown as StudyAssignment).closed_on),
      },
      {
        label: "Pain Category",
        render: (r) => text((r as unknown as StudyAssignment).pain_category?.toUpperCase()),
      },
    ],
    fields: [
      {
        // Ticked: the rest period after it is the species' routine-check rest.
        name: "is_routine_check",
        label: "Routine Health Check",
        type: "checkbox",
        defaultValue: "false",
        wide: true,
      },
      {
        // Typed, or picked from Projects' study numbers as you type. A
        // number that is a Projects study links the record to it and fills
        // the client; anything else stays as written.
        name: "study_number",
        label: "Name of the Study Date",
        type: "text",
        required: true,
        suggestStudies: true,
      },
      {
        name: "substance_type",
        label: "Substance type",
        type: "select",
        options: [
          { value: "test_article", label: "Test article" },
          { value: "controlled", label: "Controlled substance" },
          { value: "veterinary", label: "Veterinary medicine" },
        ],
      },
      { name: "dose_route", label: "Dose route", type: "text" },
      { name: "sponsor_id", label: "Client", type: "select", optionsFrom: "partners" },
      { name: "initiated_on", label: "Date of Initiation", type: "date" },
      {
        name: "closed_on",
        label: "Date of Study Close",
        type: "date",
        notBefore: {
          field: "initiated_on",
          message: "Date of Study Close cannot be before Date of Initiation.",
        },
      },
      {
        name: "pain_category",
        label: "Pain Category",
        type: "select",
        options: [
          { value: "b", label: "B" },
          { value: "c", label: "C" },
          { value: "d", label: "D" },
          { value: "e", label: "E" },
        ],
      },
    ],
  },
  vaccinations: {
    title: "Vaccinations",
    label: "Vaccination",
    addLabel: "Create Vaccination",
    emptyTitle: "No vaccinations",
    emptyDetail: "Nothing recorded, so nothing is coming due.",
    api: vaccinations,
    // Which vaccine, and what comes next (user feedback, 2026-11-18): the tab
    // used to say only that a vaccination had been given.
    columns: [
      { label: "Date", render: (r) => date((r as unknown as Vaccination).given_on) },
      { label: "Vaccine", render: (r) => text((r as unknown as Vaccination).vaccine?.name) },
      // What Needs attention and the Due Dates report read.
      { label: "Next due", render: (r) => date((r as unknown as Vaccination).next_due_on) },
      {
        label: "Performed By",
        render: (r) => text((r as unknown as Vaccination).administered_by?.name),
      },
    ],
    fields: [
      { name: "given_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      {
        name: "next_due_on",
        label: "Next due date",
        type: "date",
        // Blank for a one-off: nothing comes due.
        clearable: true,
        notBefore: { field: "given_on", message: "Next due date must be on or after Date." },
      },
      {
        name: "administered_by_id",
        label: "Performed By",
        type: "select",
        optionsFrom: "users",
        defaultToCurrentUser: true,
      },
      // From the list in Configuration; the + beside it adds one from here.
      {
        name: "vaccine_id",
        label: "Vaccine",
        type: "select",
        optionsFrom: "vaccines",
        required: true,
      },
    ],
  },
  dental: {
    title: "Dental",
    label: "Dental",
    addLabel: "Create Dental",
    emptyTitle: "No dental records",
    emptyDetail: "Nothing recorded for this animal.",
    api: dentalRecords,
    // Date · Reason · Comments, as the users renamed them (the users' update list).
    columns: [
      { label: "Date", render: (r) => date((r as unknown as DentalRecord).recorded_on) },
      { label: "Reason", render: (r) => text((r as unknown as DentalRecord).reason) },
      { label: "Comments", render: (r) => text((r as unknown as DentalRecord).comment) },
    ],
    fields: [
      { name: "recorded_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      {
        name: "reason",
        label: "Reason",
        type: "text",
        // "A drop down or type in section": earlier reasons are offered.
        suggestFrom: (rows) =>
          rows.map((r) => (r as unknown as DentalRecord).reason).filter((v): v is string => Boolean(v)),
      },
      { name: "comment", label: "Comments", type: "text", wide: true },
    ],
  },
  blood: {
    title: "Blood collection",
    label: "Blood Collection",
    addLabel: "Create Blood Collection",
    emptyTitle: "No blood collections",
    emptyDetail: "Nothing recorded for this animal.",
    api: bloodWork,
    columns: [
      { label: "Date", render: (r) => date((r as unknown as BloodWork).drawn_on) },
      { label: "Quantities (ml)", render: (r) => text((r as unknown as BloodWork).quantity_ml) },
      { label: "Vein Used", render: (r) => text((r as unknown as BloodWork).vein_used) },
      { label: "Purpose", render: (r) => text((r as unknown as BloodWork).purpose) },
      { label: "Comment", render: (r) => text((r as unknown as BloodWork).comment) },
    ],
    fields: [
      { name: "drawn_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      { name: "quantity_ml", label: "Quantities (ml)", type: "number", positive: true },
      { name: "vein_used", label: "Vein Used", type: "text" },
      { name: "purpose", label: "Purpose", type: "text" },
      { name: "comment", label: "Comment", type: "text", wide: true },
    ],
  },
  wormings: {
    title: "Worming",
    label: "Worming",
    addLabel: "Create Worming",
    emptyTitle: "No wormings",
    emptyDetail: "Nothing recorded for this animal.",
    api: wormings,
    columns: [
      { label: "Date", render: (r) => date((r as unknown as Worming).wormed_on) },
      {
        label: "Duration",
        render: (r) => {
          const row = r as unknown as Worming;
          return durationText(row.duration_count, row.duration_unit);
        },
      },
      { label: "Medication", render: (r) => text((r as unknown as Worming).medication) },
      { label: "Comment", render: (r) => text((r as unknown as Worming).comment) },
    ],
    fields: [
      { name: "wormed_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      { name: "duration_count", label: "Duration", type: "number", positive: true },
      { name: "duration_unit", label: "Unit", type: "select", options: UNIT_OPTIONS },
      { name: "medication", label: "Medication", type: "text" },
      { name: "comment", label: "Comment", type: "text", wide: true },
    ],
  },
  tbTests: {
    title: "TB testing",
    label: "TB Testing",
    addLabel: "Create TB Testing",
    emptyTitle: "No TB tests",
    emptyDetail: "Nothing recorded for this animal.",
    api: tbTests,
    toForm: (row, fields) => ({
      ...defaultToForm(row, fields),
      __readings: JSON.stringify((row as unknown as TbTest).readings ?? []),
    }),
    columns: [
      { label: "Date", render: (r) => date((r as unknown as TbTest).tested_on) },
      { label: "TB Medication", render: (r) => text((r as unknown as TbTest).medication) },
      { label: "Lot Number", render: (r) => text((r as unknown as TbTest).lot_number) },
      { label: "Expiration Date", render: (r) => date((r as unknown as TbTest).expiration_date) },
      { label: "Dose", render: (r) => text((r as unknown as TbTest).dose) },
      { label: "Location", render: (r) => text((r as unknown as TbTest).location) },
      { label: "24 Hour Results", render: (r) => readingsAt(r as unknown as TbTest, 24) },
      { label: "48 Hour Results", render: (r) => readingsAt(r as unknown as TbTest, 48) },
      { label: "72 Hour Results", render: (r) => readingsAt(r as unknown as TbTest, 72) },
      { label: "Performed By", render: (r) => text((r as unknown as TbTest).performed_by?.name) },
      { label: "Comment", render: (r) => text((r as unknown as TbTest).comment) },
    ],
    fields: [
      { name: "tested_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      { name: "medication", label: "TB Medication", type: "text" },
      // Under the medication, as the users asked (the users' update list).
      { name: "lot_number", label: "Lot Number", type: "text" },
      // The lot's expiry, not something that happened to the animal.
      { name: "expiration_date", label: "Expiration Date", type: "date", anyDate: true },
      { name: "dose", label: "Dose", type: "text" },
      // The injection site, not a cage — the form calls it Location.
      { name: "location", label: "Location", type: "text" },
      { name: "readings", label: "Results", type: "tbReadings", wide: true },
      {
        name: "performed_by_id",
        label: "Performed By",
        type: "select",
        optionsFrom: "users",
        defaultToCurrentUser: true,
      },
      { name: "comment", label: "Comment", type: "text", wide: true },
    ],
  },
  fecal: {
    title: "Fecal",
    label: "Fecal",
    addLabel: "Create Fecal",
    emptyTitle: "No fecal results",
    emptyDetail: "Nothing recorded for this animal.",
    api: fecalTests,
    columns: [
      { label: "Date", render: (r) => date((r as unknown as FecalTest).tested_on) },
      {
        label: "Result",
        render: (r) => {
          const value = (r as unknown as FecalTest).result;
          // An older free-text result is shown as written rather than hidden.
          return value ? (FECAL_RESULT_LABELS[value] ?? value) : <Blank />;
        },
      },
      { label: "Comments", render: (r) => text((r as unknown as FecalTest).comments) },
    ],
    fields: [
      { name: "tested_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      {
        name: "result",
        label: "Result",
        type: "select",
        options: [
          { value: "positive", label: "Positive" },
          { value: "negative", label: "Negative" },
        ],
      },
      { name: "comments", label: "Comments", type: "text", wide: true },
    ],
  },
  procedures: {
    title: "Procedures",
    label: "Procedure",
    addLabel: "Create Procedure",
    emptyTitle: "No procedures",
    emptyDetail: "Nothing recorded for this animal.",
    api: procedures,
    columns: [
      { label: "Date", render: (r) => date((r as unknown as AnimalProcedure).performed_on) },
      {
        label: "Procedure Type",
        render: (r) => text((r as unknown as AnimalProcedure).procedure_type),
      },
      { label: "Reason", render: (r) => text((r as unknown as AnimalProcedure).reason) },
    ],
    fields: [
      { name: "performed_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      // From the catalogue; the + beside it adds one without leaving the animal.
      { name: "procedure_type_id", label: "Procedure Type", type: "select", optionsFrom: "procedureTypes" },
      { name: "reason", label: "Reason", type: "text", wide: true },
    ],
  },
  supplementations: {
    title: "Supplementation",
    label: "Supplementation",
    addLabel: "Create Supplementation",
    emptyTitle: "No supplementation",
    emptyDetail: "Nothing recorded for this animal.",
    api: supplementations,
    columns: [
      { label: "Date", render: (r) => date((r as unknown as Supplementation).given_on) },
      {
        label: "Supplement Given",
        render: (r) => text((r as unknown as Supplementation).supplement_given),
      },
    ],
    fields: [
      { name: "given_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      { name: "supplement_given", label: "Supplement Given", type: "text", wide: true },
    ],
  },
  vetTreatments: {
    title: "Veterinary treatment",
    label: "Veterinary Treatment",
    addLabel: "Create Veterinary Treatment",
    emptyTitle: "No treatments",
    emptyDetail: "Nothing recorded for this animal.",
    api: veterinaryTreatments,
    // Prescribed · Frequency · Reason · Comment, as the users renamed them (the users' update list).
    columns: [
      { label: "Date", render: (r) => date((r as unknown as VeterinaryTreatment).treated_on) },
      { label: "Prescribed", render: (r) => text((r as unknown as VeterinaryTreatment).prescribed) },
      { label: "Frequency", render: (r) => text((r as unknown as VeterinaryTreatment).frequency) },
      { label: "Reason", render: (r) => text((r as unknown as VeterinaryTreatment).reason) },
      { label: "Comment", render: (r) => text((r as unknown as VeterinaryTreatment).comment) },
    ],
    fields: [
      { name: "treated_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      { name: "prescribed", label: "Prescribed", type: "text" },
      { name: "frequency", label: "Frequency", type: "text" },
      { name: "reason", label: "Reason", type: "text", wide: true },
      { name: "comment", label: "Comment", type: "text", wide: true },
    ],
  },
  births: {
    title: "Birth records",
    label: "Birth Record",
    addLabel: "Create Birth Record",
    emptyTitle: "No birth records",
    emptyDetail: "Nothing recorded for this animal.",
    api: birthRecords,
    columns: [
      { label: "Date", render: (r) => date((r as unknown as BirthRecord).born_on) },
      { label: "Sire", render: (r) => text((r as unknown as BirthRecord).sire) },
      { label: "Total Birth", render: (r) => text((r as unknown as BirthRecord).total_birth) },
      { label: "Number", render: (r) => text((r as unknown as BirthRecord).number) },
      {
        label: "Born Stillborn",
        render: (r) => {
          const value = (r as unknown as BirthRecord).born_stillborn;
          return value === null || value === undefined ? <Blank /> : value ? "Yes" : "No";
        },
      },
      { label: "Found Dead", render: (r) => text((r as unknown as BirthRecord).found_dead) },
      { label: "Euthanized", render: (r) => text((r as unknown as BirthRecord).euthanized) },
      { label: "Comment", render: (r) => text((r as unknown as BirthRecord).comment) },
    ],
    fields: [
      { name: "born_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      { name: "sire", label: "Sire", type: "text" },
      { name: "total_birth", label: "Total Birth", type: "number", nonNegative: true },
      { name: "number", label: "Number", type: "number", nonNegative: true },
      // A toggle, not a count (Nii, 2026-10-09).
      { name: "born_stillborn", label: "Born Stillborn", type: "checkbox", defaultValue: "false" },
      { name: "found_dead", label: "Found Dead", type: "number", nonNegative: true },
      { name: "euthanized", label: "Euthanized", type: "number", nonNegative: true },
      { name: "comment", label: "Comment", type: "text", wide: true },
    ],
  },
  cageMovements: {
    title: "Cage movements",
    label: "Cage Movement",
    addLabel: "Create Cage Movement",
    emptyTitle: "No cage movements",
    emptyDetail: "This animal has not been moved since it was recorded.",
    api: cageMovements,
    columns: [
      { label: "Date", render: (r) => date((r as unknown as CageMovement).moved_on) },
      { label: "Move From", render: (r) => text((r as unknown as CageMovement).move_from?.name) },
      { label: "Move To", render: (r) => text((r as unknown as CageMovement).move_to?.name) },
      { label: "Reason", render: (r) => text((r as unknown as CageMovement).reason) },
    ],
    fields: [
      { name: "moved_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      // From where the animal is, which nobody retypes; to where it goes,
      // which becomes its location when this is its latest movement. A
      // backdated one is history and moves nothing (QA, 2026-10-12).
      {
        name: "move_from",
        label: "Move From",
        type: "text",
        readOnly: true,
        fromRow: (r) => (r as unknown as CageMovement).move_from?.name ?? "—",
      },
      { name: "move_to_id", label: "Move To", type: "select", optionsFrom: "locations", required: true },
      { name: "reason", label: "Reason", type: "text", wide: true },
    ],
  },
  notableEvents: {
    title: "Notable events",
    label: "Notable Event",
    addLabel: "Create Notable Event",
    emptyTitle: "No notable events",
    emptyDetail: "Nothing recorded for this animal.",
    api: notableEvents,
    // Date first: the users asked for it to be the first thing entered.
    columns: [
      { label: "Date", render: (r) => date((r as unknown as NotableEvent).occurred_on) },
      { label: "Notable Events", render: (r) => text((r as unknown as NotableEvent).notable_event) },
      { label: "Comments", render: (r) => text((r as unknown as NotableEvent).comments) },
    ],
    fields: [
      { name: "occurred_on", label: "Date", type: "date", required: true, defaultValue: TODAY() },
      { name: "notable_event", label: "Notable Events", type: "text", required: true, wide: true },
      { name: "comments", label: "Comments", type: "text", wide: true },
    ],
  },
};
