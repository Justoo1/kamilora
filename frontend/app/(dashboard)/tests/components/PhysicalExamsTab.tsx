"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Eye, Pencil, Plus, Trash2 } from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import { listUserDirectory } from "@/lib/user-directory";
import { useAuth } from "@/context/auth-context";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { RecordGate, useRecordSource } from "./record-source";
import {
  EXAM_SELECTS,
  getExamParts,
  physicalExams,
  reviewPhysicalExam,
  type ExamAppearance,
  type ExamPart,
  type ExamValues,
  type PhysicalExam,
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

/**
 * The Physical tab: Date · Examined and Recorded By · Assisted By, and the
 * "Create Physical Exam" popup with the Odoo form's fields in its order (Nii,
 * 2026-10-09). Reviewed By and Reviewed Date are shown in the popup but filled
 * only by Countersign — a review attests to the exam, so it is not typed in.
 *
 * Since 2026-11-19 the form asks for the body parts the colony's exams were
 * always recorded against (Configuration → Exam parts; in the US colony the
 * eight legacy Odoo had: General Appearance, Eyes, Ears, Oral Cavity, Skin,
 * Thorax/Heart, Lung Auscultation, Abdomen), each Normal or Abnormal with a
 * note. It used to show only the newer Odoo form's ten selects, which no
 * imported US exam had, so every old exam read "select" (user feedback). An
 * exam that does carry the newer form's answers still shows them, as does a
 * company with no exam parts: other regions' exports were not checked.
 */
export function PhysicalExamsTab({
  testSystemId,
  summary,
  draft,
  birthDate,
}: {
  testSystemId: string;
  /** The last-physical and next-due line Odoo showed on this tab. */
  summary?: React.ReactNode;
  /** Exams for an animal that does not exist yet — see RecordsTab's `draft`. */
  draft?: {
    rows: ExamBody[];
    onAdd: (body: ExamBody) => void;
    onUpdate: (index: number, body: ExamBody) => void;
    onRemove: (index: number) => void;
  };
  /** No exam can be dated before the animal was born. */
  birthDate?: string | null;
}) {
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<PhysicalExam | null>(null);
  // A countersigned exam can no longer be edited, and was nowhere to be read.
  const [viewing, setViewing] = useState<PhysicalExam | null>(null);
  const [deleting, setDeleting] = useState<PhysicalExam | null>(null);
  // Countersigning has no popup, so its refusal shows on the page.
  const [error, setError] = useState<string | null>(null);
  // A save's refusal shows in the popup that made it (QA, 2026-10-12).
  const [formError, setFormError] = useState<string | null>(null);
  const close = () => {
    setAdding(false);
    setEditing(null);
    setViewing(null);
    setFormError(null);
  };
  const draftIndex = (exam: PhysicalExam) => Number(exam.id.replace("draft-", ""));

  // The animal's page here, or Veterinary Care (record-source.tsx).
  const source = useRecordSource();
  const api = (source.api ?? physicalExams) as typeof physicalExams;
  const listKey = source.queryKey ?? queryKeys.testManagement.records(testSystemId, "physicals");
  const exams = useQuery({
    queryKey: listKey,
    queryFn: () => api.list(testSystemId),
    enabled: !draft,
  });
  // Who can be named as examiner or assistant. Active accounts only: an exam
  // attests to who did it, and that must not be somebody who cannot log in.
  const users = useQuery({
    queryKey: ["users", "directory", "active"],
    queryFn: () => listUserDirectory({ activeOnly: true }),
    // Also on the create page, where held exams show their examiner by name.
    enabled: adding || editing !== null || viewing !== null || Boolean(draft),
  });
  const parts = useQuery({
    queryKey: queryKeys.testManagement.examParts(false),
    queryFn: () => getExamParts(),
  });

  const invalidate = () => {
    if (draft) return;
    qc.invalidateQueries({ queryKey: listKey });
    qc.invalidateQueries({
      queryKey: queryKeys.testManagement.records(testSystemId, "physicals"),
    });
    source.onChanged?.();
    qc.invalidateQueries({
      queryKey: queryKeys.testManagement.detail(testSystemId),
    });
  };
  const fail = (fallback: string) => (e: unknown) =>
    setError(e instanceof Error ? e.message : fallback);

  const create = useMutation({
    mutationFn: async (body: ExamBody) => {
      if (draft) {
        draft.onAdd(body);
        return body;
      }
      return api.create(testSystemId, body);
    },
    onSuccess: () => {
      close();
      invalidate();
    },
    onError: (e: unknown) =>
      setFormError(e instanceof Error ? e.message : "That exam could not be saved."),
  });
  // Until countersigned. Afterwards the server refuses, and the pencil goes.
  // A held exam on the create page is fixed or dropped the same way.
  const update = useMutation({
    mutationFn: async ({ exam, body }: { exam: PhysicalExam; body: ExamBody }) => {
      if (draft) {
        draft.onUpdate(draftIndex(exam), body);
        return body;
      }
      return api.update(testSystemId, exam.id, body);
    },
    onSuccess: () => {
      close();
      invalidate();
    },
    onError: (e: unknown) =>
      setFormError(e instanceof Error ? e.message : "That exam could not be saved."),
  });
  const remove = useMutation({
    mutationFn: async (exam: PhysicalExam) => {
      if (draft) {
        draft.onRemove(draftIndex(exam));
        return;
      }
      return api.remove(testSystemId, exam.id);
    },
    onSuccess: () => {
      setDeleting(null);
      invalidate();
    },
  });
  const review = useMutation({
    mutationFn: (examId: string) =>
      source.api?.review
        ? (source.api.review(testSystemId, examId) as Promise<PhysicalExam>)
        : reviewPhysicalExam(testSystemId, examId),
    onSuccess: () => {
      setError(null);
      invalidate();
    },
    onError: fail("That exam could not be countersigned."),
  });

  const userName = (id: string | null) => {
    if (!id) return null;
    const u = (users.data ?? []).find((x) => x.id === id);
    return u ? u.full_name || u.email : null;
  };
  // A held exam is shown as the row it will become, with everything it says,
  // so its pencil opens it filled in.
  const rows: PhysicalExam[] = draft
    ? draft.rows.map((body, i) => ({
        ...emptyExam(testSystemId),
        ...body,
        findings: [],
        id: `draft-${i}`,
        // The response carries the vitals as decimal strings.
        heart_rate: body.heart_rate == null ? null : String(body.heart_rate),
        respiratory_rate: body.respiratory_rate == null ? null : String(body.respiratory_rate),
        examiner: body.examiner_id ? { id: body.examiner_id, name: userName(body.examiner_id) ?? "" } : null,
        assisted_by: body.assisted_by_id
          ? { id: body.assisted_by_id, name: userName(body.assisted_by_id) ?? "" }
          : null,
      }))
    : (exams.data ?? []);

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h2 className="text-sm font-medium text-foreground">Physical exams</h2>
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
        open={adding || editing !== null || viewing !== null}
        onClose={close}
        title={viewing ? "Physical Exam" : editing ? "Edit Physical Exam" : "Create Physical Exam"}
        maxWidth="max-w-2xl"
      >
        <ExamForm
          key={(viewing ?? editing)?.id ?? "new"}
          users={users.data ?? []}
          parts={parts.data ?? []}
          initial={viewing ?? editing}
          readOnly={viewing !== null}
          pending={create.isPending || update.isPending}
          onSubmit={(body) => (editing ? update.mutate({ exam: editing, body }) : create.mutate(body))}
          birthDate={birthDate}
          serverError={formError}
        />
      </Modal>

      <ConfirmDialog
        open={deleting !== null}
        title="Delete this physical exam?"
        message={
          draft
            ? "It is taken off the exams waiting to be saved with the animal."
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

      {error ? (
        <div className="mb-3">
          <ErrorState message={error} />
        </div>
      ) : null}

      {exams.isLoading ? <TableSkeleton rows={3} /> : null}
      {exams.isError ? <ErrorState message="Exams could not be loaded." /> : null}

      {(draft || exams.data) && rows.length === 0 ? (
        <EmptyState
          title="No physical exams"
          detail={
            draft
              ? "Exams recorded here are saved with the animal."
              : "This animal has never been examined, which is not the same as being overdue."
          }
        />
      ) : null}

      {rows.length > 0 ? (
        <div className="overflow-x-auto rounded-xl border border-border">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40 text-left text-xs text-muted-foreground">
                <th className="px-3 py-2 font-medium">Date</th>
                <th className="px-3 py-2 font-medium">Examined and Recorded By</th>
                <th className="px-3 py-2 font-medium">Assisted By</th>
                <th className="px-3 py-2 font-medium">Findings</th>
                <th className="w-56 px-3 py-2" aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {rows.map((exam) => (
                <tr key={exam.id} className="border-b border-border last:border-0">
                  <td className="px-3 py-2">
                    <DateText value={exam.examined_on} />
                  </td>
                  <td className="px-3 py-2">{exam.examiner?.name || <Blank />}</td>
                  <td className="px-3 py-2">{exam.assisted_by?.name || <Blank />}</td>
                  <td className="max-w-[16rem] truncate px-3 py-2" title={findingsSummary(exam) ?? undefined}>
                    {findingsSummary(exam) ?? <Blank />}
                  </td>
                  <td className="px-3 py-2">
                    {draft ? (
                      <span className="flex items-center justify-end gap-1">
                        <RecordGate action="create">
                          <button
                            type="button"
                            onClick={() => {
                              setFormError(null);
                              setEditing(exam);
                            }}
                            aria-label="Edit physical exam"
                            title="Edit"
                            className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                          >
                            <Pencil className="size-4" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleting(exam)}
                            aria-label="Delete physical exam"
                            title="Delete"
                            className="rounded-md p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                          >
                            <Trash2 className="size-4" />
                          </button>
                        </RecordGate>
                      </span>
                    ) : (
                      <RowActions
                        exam={exam}
                        reviewing={review.isPending}
                        onReview={() => review.mutate(exam.id)}
                        onView={() => setViewing(exam)}
                        onEdit={() => setEditing(exam)}
                        onDelete={() => setDeleting(exam)}
                      />
                    )}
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

function RowActions({
  exam,
  reviewing,
  onReview,
  onView,
  onEdit,
  onDelete,
}: {
  exam: PhysicalExam;
  reviewing: boolean;
  onReview: () => void;
  onView: () => void;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const view = (
    <button
      type="button"
      onClick={onView}
      aria-label="View physical exam"
      title="View"
      className="shrink-0 rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
    >
      <Eye className="size-4" />
    </button>
  );
  if (exam.is_reviewed) {
    // Who countersigned and when, on the row itself: a reviewed exam can no
    // longer be opened, so a bare "Reviewed" left the Reviewed By and
    // Reviewed Date it was given nowhere to be read (Nii's how-to dry run,
    // 2026-10-12).
    return (
      <span className="flex items-start justify-end gap-2">
      {view}
      <span className="inline-flex items-start gap-1 text-xs text-emerald-700 dark:text-emerald-400">
        <CheckCircle2 className="mt-px size-3.5 shrink-0" />
        <span>
          Reviewed
          {exam.reviewed_by ? <> by {exam.reviewed_by.name}</> : null}
          {exam.reviewed_on ? (
            <>
              {" "}
              on <DateText value={exam.reviewed_on} />
            </>
          ) : null}
        </span>
      </span>
      </span>
    );
  }
  return (
    <span className="flex items-center justify-end gap-1">
      {view}
      <RecordGate action="update">
        <button
          type="button"
          onClick={onEdit}
          aria-label="Edit physical exam"
          title="Edit"
          className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <Pencil className="size-4" />
        </button>
      </RecordGate>
      <RecordGate action="delete">
        <button
          type="button"
          onClick={onDelete}
          aria-label="Delete physical exam"
          title="Delete"
          className="rounded-md p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
        >
          <Trash2 className="size-4" />
        </button>
      </RecordGate>
      {/* Shown to anyone holding `review_exam`; the server still refuses it on
          your own exam, and its message says so. */}
      <RecordGate action="review">
        <button
          type="button"
          onClick={onReview}
          disabled={reviewing}
          className="rounded-lg border border-border px-2.5 py-1 text-xs font-medium hover:bg-muted disabled:opacity-50"
        >
          {reviewing ? "Signing…" : "Countersign"}
        </button>
      </RecordGate>
    </span>
  );
}

/** What the exam form submits. The newer form's answers go only when the
 *  form showed them, so saving an exam never blanks what it could not see. */
export type ExamBody = {
  examined_on: string;
  examiner_id: string | null;
  assisted_by_id: string | null;
  comment: string | null;
  findings?: { part_id: string; appearance: ExamAppearance; description: string | null }[];
} & Partial<ExamValues>;

const NEWER_FIELDS = [...EXAM_SELECTS.map((f) => f.name), "heart_rate", "respiratory_rate"];
const SYSTEM_FIELDS = EXAM_SELECTS.slice(3);

/** Whether the exam carries any answer of the newer Odoo form. */
function hasNewerAnswers(exam: PhysicalExam | null | undefined): boolean {
  if (!exam) return false;
  const values = exam as unknown as Record<string, unknown>;
  return NEWER_FIELDS.some((name) => values[name] != null && values[name] !== "");
}

/** The row's one-line reading: what was abnormal, else that all was normal. */
function findingsSummary(exam: PhysicalExam): string | null {
  const values = exam as unknown as Record<string, unknown>;
  const answers = [
    ...exam.findings.map((f) => ({ label: f.part?.name ?? "", appearance: f.appearance as string })),
    ...SYSTEM_FIELDS.filter((f) => values[f.name]).map((f) => ({
      label: f.label,
      appearance: String(values[f.name]),
    })),
  ];
  if (answers.length === 0) return null;
  const abnormal = answers.filter((a) => a.appearance === "abnormal").map((a) => a.label);
  return abnormal.length > 0 ? `Abnormal: ${abnormal.join(", ")}` : "All normal";
}

function emptyExam(testSystemId: string): PhysicalExam {
  return {
    id: "",
    test_system_id: testSystemId,
    examined_on: "",
    examiner: null,
    assisted_by: null,
    reviewed_by: null,
    reviewed_on: null,
    comment: null,
    findings: [],
    is_reviewed: false,
    body_condition: null,
    mucous_membrane: null,
    hydration: null,
    heart_rate: null,
    respiratory_rate: null,
    integumentary: null,
    face: null,
    ears: null,
    eyes: null,
    respiratory_system: null,
    cardiovascular_system: null,
    lymph_nodes: null,
    abdominal_palpation: null,
    musculoskeletal: null,
    reproductive_system: null,
  };
}

const inputClass = "rounded-lg border border-border bg-background px-2 py-1.5 text-sm";

function ExamForm({
  users,
  parts,
  initial,
  readOnly = false,
  pending,
  onSubmit,
  birthDate,
  serverError,
}: {
  users: { id: string; full_name: string | null; email: string }[];
  /** The body parts an exam answers for, from Configuration. */
  parts: ExamPart[];
  /** Shown, not edited: a countersigned exam, or a page that only reads. */
  readOnly?: boolean;
  /** The exam being edited, else a new one. */
  initial?: PhysicalExam | null;
  pending: boolean;
  onSubmit: (body: ExamBody) => void;
  birthDate?: string | null;
  /** What the server said, shown above the buttons. */
  serverError?: string | null;
}) {
  const { state } = useAuth();
  const showDate = useFormatDate();
  const [errors, setErrors] = useState<Record<string, string>>({});
  const errorFor = (name: string) =>
    errors[name] ? (
      <span className="text-xs text-destructive" role="alert">
        {errors[name]}
      </span>
    ) : null;
  const me = state.status === "authenticated" ? state.user.id : "";
  const [examinedOn, setExaminedOn] = useState(initial?.examined_on ?? todayISO);
  // Odoo's "Examined and Recorded By" defaulted to you and could be changed —
  // a technician entering the vet's sheet picks the vet.
  const [examiner, setExaminer] = useState(initial?.examiner?.id ?? me);
  const [assistant, setAssistant] = useState(initial?.assisted_by?.id ?? "");
  const [comment, setComment] = useState(initial?.comment ?? "");
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      [...EXAM_SELECTS.map((f) => f.name), "heart_rate", "respiratory_rate"].map((name) => [
        name,
        String((initial as Record<string, unknown> | null | undefined)?.[name] ?? ""),
      ]),
    ),
  );
  const set = (name: string, value: string) => setValues((v) => ({ ...v, [name]: value }));
  // One line per body part: the active ones, and any this exam answered for
  // that has since been retired.
  const [answers, setAnswers] = useState<Record<string, { appearance: string; description: string }>>(
    () =>
      Object.fromEntries(
        (initial?.findings ?? []).map((f) => [
          f.part_id,
          { appearance: f.appearance, description: f.description ?? "" },
        ]),
      ),
  );
  const partRows = [
    ...parts.map((part) => ({ id: part.id, name: part.name })),
    ...(initial?.findings ?? [])
      .filter((f) => !parts.some((part) => part.id === f.part_id))
      .map((f) => ({ id: f.part_id, name: f.part?.name ?? "Retired part" })),
  ];
  const answer = (id: string) => answers[id] ?? { appearance: "", description: "" };
  const setAnswer = (id: string, change: Partial<{ appearance: string; description: string }>) =>
    setAnswers((all) => ({ ...all, [id]: { ...answer(id), ...change } }));
  // The newer form's fields, for an exam that has them or a colony with no
  // exam parts to answer for.
  const showNewer = hasNewerAnswers(initial) || partRows.length === 0;

  const userOptions = users.map((u) => (
    <option key={u.id} value={u.id}>
      {u.full_name || u.email}
    </option>
  ));
  const select = (name: string, label: string, options: readonly { value: string; label: string }[]) => (
    <label key={name} className="flex flex-col gap-1 text-xs">
      <span className="text-muted-foreground">{label}</span>
      <select value={values[name]} onChange={(e) => set(name, e.target.value)} className={inputClass}>
        <option value="">select</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
  const number = (name: string, label: string) => (
    <div key={name} className="flex flex-col gap-1">
    <label className="flex flex-col gap-1 text-xs">
      <span className="text-muted-foreground">{label}</span>
      <input
        type="number"
        step="any"
        min="0"
        placeholder="0.00"
        value={values[name]}
        onChange={(e) => set(name, e.target.value)}
        className={inputClass}
      />
    </label>
    {errorFor(name)}
    </div>
  );
  // The form's order: the three selects, the two vitals, then the systems.
  const [bodyCondition, mucous, hydration, ...systems] = EXAM_SELECTS;

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        const found: Record<string, string> = {};
        if (!examinedOn) found.examined_on = "Required.";
        if (birthDate && examinedOn && examinedOn < birthDate) {
          found.examined_on = `The date is before the date of birth, ${showDate(birthDate)}.`;
        }
        for (const [name, label] of [
          ["heart_rate", "Heart Rate"],
          ["respiratory_rate", "Respiratory Rate"],
        ] as const) {
          if (values[name] !== "" && Number(values[name]) < 0) found[name] = `${label} cannot be below 0.`;
        }
        setErrors(found);
        if (Object.keys(found).length > 0) return;
        const exam = Object.fromEntries(
          Object.entries(values).map(([name, v]) => [
            name,
            v === "" ? null : name === "heart_rate" || name === "respiratory_rate" ? Number(v) : v,
          ]),
        ) as ExamValues;
        onSubmit({
          examined_on: examinedOn,
          examiner_id: examiner || null,
          assisted_by_id: assistant || null,
          comment: comment || null,
          findings: partRows
            .filter((part) => answer(part.id).appearance)
            .map((part) => ({
              part_id: part.id,
              appearance: answer(part.id).appearance as ExamAppearance,
              description: answer(part.id).description.trim() || null,
            })),
          ...(showNewer ? exam : {}),
        });
      }}
    >
      <fieldset disabled={readOnly} className="grid gap-3 sm:grid-cols-2">
      <div className="flex flex-col gap-1">
      <label className="flex flex-col gap-1 text-xs">
        <span className="text-muted-foreground">Date *</span>
        <input
          type="date"
          required
          min={birthDate ?? undefined}
          value={examinedOn}
          onChange={(e) => setExaminedOn(e.target.value)}
          className={inputClass}
        />
      </label>
      {errorFor("examined_on")}
      </div>
      <label className="flex flex-col gap-1 text-xs">
        <span className="text-muted-foreground">Examined and Recorded By</span>
        <select value={examiner} onChange={(e) => setExaminer(e.target.value)} className={inputClass}>
          <option value="">—</option>
          {userOptions}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-xs">
        <span className="text-muted-foreground">Assisted By</span>
        <select value={assistant} onChange={(e) => setAssistant(e.target.value)} className={inputClass}>
          <option value="">—</option>
          {userOptions}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-xs">
        <span className="text-muted-foreground">Reviewed By</span>
        <input readOnly value={initial?.reviewed_by?.name ?? ""} placeholder="Set by Countersign" className={`${inputClass} bg-muted/40`} />
      </label>
      <label className="flex flex-col gap-1 text-xs">
        <span className="text-muted-foreground">Reviewed Date</span>
        <input readOnly value={initial?.reviewed_on ?? ""} placeholder="Set by Countersign" className={`${inputClass} bg-muted/40`} />
      </label>
      <label className="flex flex-col gap-1 text-xs sm:col-span-2">
        <span className="text-muted-foreground">Comment Section</span>
        <textarea
          rows={2}
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          className={inputClass}
        />
      </label>

      {partRows.map((part) => (
        <div key={part.id} className="grid grid-cols-[minmax(0,10rem)_8rem_1fr] items-center gap-2 text-xs sm:col-span-2">
          <span className="truncate text-muted-foreground" title={part.name}>{part.name}</span>
          <select
            aria-label={part.name}
            value={answer(part.id).appearance}
            onChange={(e) => setAnswer(part.id, { appearance: e.target.value })}
            className={inputClass}
          >
            <option value="">—</option>
            <option value="normal">Normal</option>
            <option value="abnormal">Abnormal</option>
          </select>
          <input
            aria-label={`${part.name} note`}
            value={answer(part.id).description}
            onChange={(e) => setAnswer(part.id, { description: e.target.value })}
            maxLength={2000}
            className={inputClass}
          />
        </div>
      ))}

      {showNewer ? (
        <>
          {select(bodyCondition.name, bodyCondition.label, bodyCondition.options)}
          {select(mucous.name, mucous.label, mucous.options)}
          {select(hydration.name, hydration.label, hydration.options)}
          {number("heart_rate", "Heart Rate")}
          {number("respiratory_rate", "Respiratory Rate")}
          {systems.map((f) => select(f.name, f.label, f.options))}
        </>
      ) : null}
      </fieldset>

      {readOnly ? null : (
      <>
      {serverError ? (
        <div className="mt-3" role="alert">
          <ErrorState message={serverError} />
        </div>
      ) : null}
      <div className="flex justify-end gap-2 pt-3">
        <button
          type="submit"
          disabled={pending}
          className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground disabled:opacity-50"
        >
          {pending ? "Saving…" : "Save"}
        </button>
      </div>
      </>
      )}
    </form>
  );
}
