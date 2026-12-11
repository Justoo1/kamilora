"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { FilePenLine, Loader2, Lock, PenLine, Plus, Scale, Thermometer } from "lucide-react";

import {
  createNote,
  amendNote,
  deleteNote,
  fetchNotes,
  formatGrams,
  signNote,
  updateNote,
  type ExamNote,
  type ExamNoteInput,
  type VetCase,
  VET_LIMITS,
  decimalPlaces,
  needsWeightConfirmation,
} from "@/lib/veterinary";
import { clearField, fieldErrorsFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { ErpSelect } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SignatureConfirmDialog } from "@/components/shared/SignatureConfirmDialog";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

import { cn } from "@/lib/utils";

import { DialogError, FieldError, FormError, WeightConfirm } from "./CaseDialogs";
import { EmptyHint, messageFor, refreshTimeline, useVetDates } from "./ui";

const INPUT =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

const SOAP: { key: "subjective" | "objective" | "assessment" | "plan"; letter: string; label: string; hint: string }[] = [
  { key: "subjective", letter: "S", label: "Subjective", hint: "History, what staff report, behaviour" },
  { key: "objective", letter: "O", label: "Objective", hint: "Exam findings, measurements" },
  { key: "assessment", letter: "A", label: "Assessment", hint: "Diagnosis / differentials" },
  { key: "plan", letter: "P", label: "Plan", hint: "Treatment, tests, recheck" },
];

function NoteEditor({
  vetCase,
  initial,
  mode,
  onCancel,
  onSaved,
}: {
  vetCase: VetCase;
  initial?: ExamNote;
  mode: "new" | "edit" | "amend";
  onCancel: () => void;
  onSaved: () => void;
}) {
  const [values, setValues] = useState<ExamNoteInput>({
    test_system_id: initial?.test_system_id ?? (vetCase.animals.length === 1 ? vetCase.animals[0].id : null),
    subjective: initial?.subjective ?? "",
    objective: initial?.objective ?? "",
    assessment: initial?.assessment ?? "",
    plan: initial?.plan ?? "",
    temperature_c: initial?.temperature_c ?? "",
    heart_rate: initial?.heart_rate ?? null,
    respiratory_rate: initial?.respiratory_rate ?? null,
    weight_grams: mode === "amend" ? "" : initial?.weight_grams ?? "",
    bcs_score: initial?.bcs_score ?? "",
  });
  const [initialValues] = useState(values);
  const [errors, setErrors] = useState<FieldErrors>({});
  // Set when the API flags the weight as implausible for the animal; the
  // note saves once the person confirms it (or changes the weight).
  const [weightDoubt, setWeightDoubt] = useState<string | null>(null);
  const [confirmWeight, setConfirmWeight] = useState(false);
  const set = <K extends keyof ExamNoteInput>(k: K, v: ExamNoteInput[K]) => {
    setValues((s) => ({ ...s, [k]: v }));
    setErrors((e) => clearField(clearField(e, String(k)), "form"));
    if (k === "weight_grams" || k === "test_system_id") {
      setWeightDoubt(null);
      setConfirmWeight(false);
    }
  };
  const dirty = (Object.keys(values) as (keyof ExamNoteInput)[]).some((k) => values[k] !== initialValues[k]);

  // Signing re-authenticates the author with their signature PIN, asked for
  // in a dialog after the note itself has passed validation.
  const [signOpen, setSignOpen] = useState(false);
  const save = useMutation({
    mutationFn: ({ sign, pin }: { sign: boolean; pin?: string }) => {
      const fields: ExamNoteInput = {
        ...values,
        temperature_c: values.temperature_c || null,
        weight_grams: values.weight_grams || null,
        bcs_score: values.bcs_score || null,
        confirm_weight: confirmWeight,
      };
      if (mode === "edit" && initial) {
        return updateNote(initial.id, fields).then((n) => (sign && pin ? signNote(n.id, pin) : n));
      }
      if (mode === "amend" && initial) return amendNote(initial.id, { ...fields, sign, pin });
      return createNote(vetCase.id, { ...fields, sign, pin });
    },
    onSuccess: (_note, { sign }) => {
      setErrors({});
      setSignOpen(false);
      toast(sign ? "Note signed" : "Saved");
      onSaved();
    },
    onError: (err) => {
      if (needsWeightConfirmation(err)) {
        // Checked before the PIN, so nothing was signed: back to the form.
        setSignOpen(false);
        setWeightDoubt((err as Error).message);
        setErrors({});
        return;
      }
      setErrors(fieldErrorsFrom(err));
    },
  });
  const { guard, dialog } = useUnsavedChanges(dirty && !save.isPending && !save.isSuccess);

  /** Mirrors the API's bounds so every problem is listed at once (CB-18). */
  function validate(): FieldErrors {
    const out: FieldErrors = {};
    const hasContent = SOAP.some((s) => (values[s.key] ?? "").toString().trim()) ||
      values.temperature_c || values.heart_rate || values.respiratory_rate || values.weight_grams || values.bcs_score;
    if (!hasContent) out.form = "Record at least one finding.";
    const t = values.temperature_c ? Number(values.temperature_c) : null;
    if (t !== null && (!Number.isFinite(t) || t < 20 || t > 46)) out.temperature_c = "Temperature must be between 20 and 46 °C.";
    else if (values.temperature_c && decimalPlaces(values.temperature_c) > 1) out.temperature_c = "Temperature can have at most 1 decimal place.";
    if (values.heart_rate != null && (values.heart_rate < 1 || values.heart_rate > 1000 || !Number.isInteger(values.heart_rate)))
      out.heart_rate = "Heart rate must be a whole number from 1 to 1000.";
    if (values.respiratory_rate != null && (values.respiratory_rate < 1 || values.respiratory_rate > 400 || !Number.isInteger(values.respiratory_rate)))
      out.respiratory_rate = "Respiratory rate must be a whole number from 1 to 400.";
    if (values.weight_grams) {
      const w = Number(values.weight_grams);
      if (!Number.isFinite(w) || w <= 0) out.weight_grams = "Weight must be greater than zero.";
      else if (w > VET_LIMITS.maxGrams) out.weight_grams = "Weight is too large.";
      else if (decimalPlaces(values.weight_grams) > 4) out.weight_grams = "Weight can have at most 4 decimal places.";
      if (!values.test_system_id) out.test_system_id = "Pick the animal this weight belongs to.";
    }
    return out;
  }

  function go(sign: boolean) {
    const found = validate();
    if (weightDoubt && !confirmWeight) found.weight_grams = "Check the weight, or confirm it is correct.";
    setErrors(found);
    if (Object.keys(found).length) return;
    if (sign) {
      save.reset();
      setSignOpen(true);
    } else {
      save.mutate({ sign: false });
    }
  }

  return (
    <div className="space-y-4 rounded-xl border border-primary/30 bg-primary/[0.02] p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold text-foreground">
          {mode === "amend" ? "Amend signed note" : mode === "edit" ? "Edit draft note" : "New exam note"}
        </p>
        {vetCase.animals.length > 1 && (
          <SearchableSelect
            className="w-56"
            value={values.test_system_id ?? ""}
            onChange={(v) => set("test_system_id", v || null)}
            options={[
              { value: "", label: "All animals on this case" },
              ...vetCase.animals.map((a) => ({ value: a.id, label: a.name })),
            ]}
            placeholder="All animals on this case"
          />
        )}
        <FieldError message={errors.test_system_id} />
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <label className="block">
          <span className="mb-1 flex items-center gap-1 text-[11px] text-muted-foreground"><Thermometer className="size-3" /> Temp °C</span>
          <input type="number" min={20} max={46} step="0.1" value={values.temperature_c ?? ""} onChange={(e) => set("temperature_c", e.target.value)} className={INPUT} />
          <FieldError message={errors.temperature_c} />
        </label>
        <label className="block">
          <span className="mb-1 block text-[11px] text-muted-foreground">HR /min</span>
          <input type="number" min={1} max={1000} step={1} value={values.heart_rate ?? ""} onChange={(e) => set("heart_rate", e.target.value ? Number(e.target.value) : null)} className={INPUT} />
          <FieldError message={errors.heart_rate} />
        </label>
        <label className="block">
          <span className="mb-1 block text-[11px] text-muted-foreground">RR /min</span>
          <input type="number" min={1} max={400} step={1} value={values.respiratory_rate ?? ""} onChange={(e) => set("respiratory_rate", e.target.value ? Number(e.target.value) : null)} className={INPUT} />
          <FieldError message={errors.respiratory_rate} />
        </label>
        <label className="block">
          <span className="mb-1 flex items-center gap-1 text-[11px] text-muted-foreground"><Scale className="size-3" /> Weight g</span>
          <input type="number" min={0} max={VET_LIMITS.maxGrams} step="0.1" value={values.weight_grams ?? ""} onChange={(e) => set("weight_grams", e.target.value)} className={INPUT} />
          <FieldError message={errors.weight_grams} />
        </label>
        <label className="block">
          <span className="mb-1 block text-[11px] text-muted-foreground">BCS (1–5)</span>
          <ErpSelect value={values.bcs_score ?? ""} onChange={(e) => set("bcs_score", e.target.value)} className="h-[38px]">
            <option value="">—</option>
            {["1", "1.5", "2", "2.5", "3", "3.5", "4", "4.5", "5"].map((b) => (
              <option key={b} value={b}>{b}</option>
            ))}
          </ErpSelect>
        </label>
      </div>

      <WeightConfirm
        doubt={weightDoubt}
        confirmed={confirmWeight}
        onConfirmedChange={(v) => {
          setConfirmWeight(v);
          setErrors((e) => clearField(e, "weight_grams"));
        }}
      />

      <div className="grid gap-3 md:grid-cols-2">
        {SOAP.map((s) => (
          <label key={s.key} className="block">
            <span className="mb-1 flex items-center gap-1.5 text-xs font-medium text-foreground">
              <span className="flex size-5 items-center justify-center rounded bg-primary/10 font-mono text-[11px] text-primary">{s.letter}</span>
              {s.label}
              <span className="font-normal text-muted-foreground">· {s.hint}</span>
            </span>
            <textarea
              value={(values[s.key] as string) ?? ""}
              maxLength={VET_LIMITS.longText}
              onChange={(e) => set(s.key, e.target.value)}
              rows={3}
              className={INPUT}
            />
            <FieldError message={errors[s.key]} />
          </label>
        ))}
      </div>

      <p className="text-[11px] text-muted-foreground">
        Signing locks the note. A weight on a signed note is written to the animal&apos;s colony record.
      </p>
      {errors.form && <DialogError error={errors.form} />}
      <FormError error={save.error} />
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" onClick={() => guard(onCancel)} className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50">
          Cancel
        </button>
        {mode !== "amend" && (
          <button
            type="button"
            disabled={save.isPending}
            onClick={() => go(false)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-60"
          >
            Save draft
          </button>
        )}
        <button
          type="button"
          disabled={save.isPending}
          onClick={() => go(true)}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
        >
          {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Lock className="size-3.5" />}
          Sign note
        </button>
      </div>
      {signOpen && (
        <SignatureConfirmDialog
          credential="pin"
          title="Sign exam note"
          attestationText="Signing locks this note as your clinical record. It can't be edited afterwards — only amended."
          showReason={false}
          submitLabel="Sign note"
          pending={save.isPending}
          error={save.error}
          onCancel={() => {
            save.reset();
            setSignOpen(false);
          }}
          onSubmit={({ pin }) => save.mutate({ sign: true, pin })}
        />
      )}
      {dialog}
    </div>
  );
}

function NoteCard({
  note,
  superseded,
  onEdit,
  onAmend,
  onDelete,
  onSign,
  signing,
}: {
  note: ExamNote;
  superseded: boolean;
  onEdit: () => void;
  onAmend: () => void;
  onDelete: () => void;
  onSign: () => void;
  signing: boolean;
}) {
  const vitals = [
    note.temperature_c && `T ${note.temperature_c} °C`,
    note.heart_rate && `HR ${note.heart_rate}`,
    note.respiratory_rate && `RR ${note.respiratory_rate}`,
    note.weight_grams && `Wt ${formatGrams(note.weight_grams)}`,
    note.bcs_score && `BCS ${Number(note.bcs_score)}`,
  ].filter(Boolean) as string[];
  const { formatDateTime } = useVetDates();
  return (
    <article className={cn("rounded-xl border bg-card p-4", superseded ? "border-dashed border-border opacity-70" : "border-border")}>
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-sm font-medium text-foreground">
            {formatDateTime(note.exam_at)}
            {note.animal && <span className="text-muted-foreground"> · {note.animal.name}</span>}
          </p>
          <p className="text-[11px] text-muted-foreground">
            {note.signed_at ? (
              <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400">
                <Lock className="size-3" /> Signed by {note.signed_by?.name} · {formatDateTime(note.signed_at)}
              </span>
            ) : (
              <span className="text-amber-600">Draft by {note.author?.name}</span>
            )}
            {note.amends_id && <span className="ml-1.5">· amendment</span>}
            {superseded && <span className="ml-1.5 font-medium">· superseded by an amendment</span>}
            {note.weight_recorded && <span className="ml-1.5">· weight on colony record</span>}
          </p>
        </div>
        <PermissionGate appId="veterinary" action="treat">
          <div className="flex items-center gap-1">
            {note.signed_at ? (
              !superseded && (
                <button type="button" onClick={onAmend} className="flex items-center gap-1 rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground">
                  <FilePenLine className="size-3.5" /> Amend
                </button>
              )
            ) : (
              <>
                <button type="button" onClick={onEdit} className="rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground">Edit</button>
                <button type="button" onClick={onDelete} className="rounded-md px-2 py-1 text-xs text-destructive hover:bg-destructive/10">Delete</button>
                <button
                  type="button"
                  onClick={onSign}
                  disabled={signing}
                  className="flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-xs text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
                >
                  <Lock className="size-3" /> Sign
                </button>
              </>
            )}
          </div>
        </PermissionGate>
      </header>
      {vitals.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {vitals.map((v) => (
            <span key={v} className="rounded-md bg-muted px-2 py-0.5 font-mono text-[11px] text-foreground">{v}</span>
          ))}
        </div>
      )}
      <dl className="mt-3 grid gap-3 md:grid-cols-2">
        {SOAP.filter((s) => note[s.key]).map((s) => (
          <div key={s.key}>
            <dt className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{s.label}</dt>
            <dd className="whitespace-pre-wrap text-sm text-foreground">{note[s.key]}</dd>
          </div>
        ))}
      </dl>
    </article>
  );
}

export function ExamNotesTab({ vetCase }: { vetCase: VetCase }) {
  const qc = useQueryClient();
  const [editor, setEditor] = useState<{ mode: "new" | "edit" | "amend"; note?: ExamNote } | null>(null);
  const [deleting, setDeleting] = useState<ExamNote | null>(null);
  const key = queryKeys.veterinary.cases.notes(vetCase.id);
  const { data: notes = [], isLoading, error } = useQuery({ queryKey: key, queryFn: () => fetchNotes(vetCase.id) });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: key });
    qc.invalidateQueries({ queryKey: queryKeys.veterinary.animals.summary(vetCase.animals[0]?.id ?? "") });
    qc.invalidateQueries({ queryKey: queryKeys.veterinary.cases.detail(vetCase.id) });
    refreshTimeline("veterinary_case", vetCase.id);
  };
  // The draft whose Sign button was pressed; its PIN dialog is open.
  const [signing, setSigning] = useState<ExamNote | null>(null);
  const sign = useMutation({
    mutationFn: ({ id, pin }: { id: string; pin: string }) => signNote(id, pin),
    onSuccess: () => {
      setSigning(null);
      toast("Note signed");
      refresh();
    },
  });
  const del = useMutation({
    mutationFn: (id: string) => deleteNote(id),
    onSuccess: () => {
      setDeleting(null);
      toast("Draft note deleted");
      refresh();
    },
  });
  const open = vetCase.state !== "completed" && vetCase.state !== "cancelled";

  return (
    <div className="space-y-4">
      {editor ? (
        <NoteEditor
          vetCase={vetCase}
          mode={editor.mode}
          initial={editor.note}
          onCancel={() => setEditor(null)}
          onSaved={() => {
            setEditor(null);
            refresh();
          }}
        />
      ) : (
        open && (
          <PermissionGate appId="veterinary" action="treat">
            <button
              type="button"
              onClick={() => setEditor({ mode: "new" })}
              className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-dashed border-border py-3 text-sm font-medium text-muted-foreground hover:border-primary/50 hover:text-primary"
            >
              <Plus className="size-4" /> Add exam note
            </button>
          </PermissionGate>
        )
      )}
      {error && <DialogError error={error} />}
      {isLoading ? (
        <div className="h-24 animate-pulse rounded-xl bg-muted/40" />
      ) : notes.length === 0 ? (
        <EmptyHint icon={PenLine} title="No exam notes yet" hint="SOAP notes recorded by the veterinary team appear here, newest first." />
      ) : (
        notes.map((n) => (
          <NoteCard
            key={n.id}
            note={n}
            superseded={n.amended_by_ids.length > 0}
            onEdit={() => setEditor({ mode: "edit", note: n })}
            onAmend={() => setEditor({ mode: "amend", note: n })}
            onDelete={() => setDeleting(n)}
            onSign={() => {
              sign.reset();
              setSigning(n);
            }}
            signing={sign.isPending}
          />
        ))
      )}
      {signing && (
        <SignatureConfirmDialog
          credential="pin"
          title="Sign exam note"
          attestationText="Signing locks this note as your clinical record. It can't be edited afterwards — only amended."
          showReason={false}
          submitLabel="Sign note"
          pending={sign.isPending}
          error={sign.error}
          onCancel={() => {
            sign.reset();
            setSigning(null);
          }}
          onSubmit={({ pin }) => sign.mutate({ id: signing.id, pin })}
        />
      )}
      <ConfirmDialog
        open={!!deleting}
        title="Delete draft note?"
        message="Only unsigned drafts can be deleted."
        confirmLabel="Delete"
        destructive
        pending={del.isPending}
        error={del.error ? messageFor(del.error) : undefined}
        onConfirm={() => deleting && del.mutate(deleting.id)}
        onCancel={() => {
          setDeleting(null);
          del.reset();
        }}
      />
    </div>
  );
}
