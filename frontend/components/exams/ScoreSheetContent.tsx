"use client";

/**
 * The score sheet: one class subject's students against its assessments
 * for a term (`/exams/scores?term_id=&class_subject_id=`).
 *
 * A cell is one text field: a mark, `ABS` (absent, counts as 0), `EX`
 * (exempt, left out) or blank (not entered). The menu beside it does the
 * same without typing. Nothing is rounded or coerced: a letter, a third
 * decimal or a mark above the assessment's maximum is refused under the
 * cell, and Save stays disabled until it is fixed. Only the cells that
 * changed are sent; the class score, exam score, total, grade and position
 * columns are the server's, as of the last save.
 *
 * Enter moves down the column, as in a spreadsheet. Students with scores
 * here who are no longer on the subject are shown greyed and read-only.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, MoreHorizontal, Plus, Upload } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { EmptyState, GhostButton, PageHeader, PrimaryButton, StatusPill } from "@/components/erp";
import { fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  COMPONENT_LABELS,
  SCORE_STATUS_SHORT,
  exportSheet,
  formatMark,
  getSheet,
  listClassSubjectOptions,
  ordinal,
  saveSheet,
  type Component,
  type ScoreCell,
  type ScoreInput,
  type ScoreStatus,
  type Sheet,
  type SheetColumn,
  type SheetKey,
} from "@/lib/exams";
import { scoresEntryId } from "@/lib/offline/outbox";
import { useOfflineState } from "@/lib/offline/use-offline";
import { queryKeys } from "@/lib/query-keys";
import { defaultTermId, fetchAcademicYears, termOptions } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { fileSlug, saveBlob } from "./files";
import { ScoreImportDialog } from "./ScoreImportDialog";

/** `mine`: "" = on for someone who works only on their own subjects, else off;
 *  "1" / "0" = chosen. */
const FILTER_DEFAULTS = { term_id: "", class_subject_id: "", mine: "" };

// ── Cells ─────────────────────────────────────────────────────────────────────

/** What a cell's text means. `status: null` = not entered / cleared. */
export interface ParsedCell {
  status: ScoreStatus | null;
  score: number | null;
  error?: string;
}

const ABSENT = /^(a|abs|absent)$/i;
const EXEMPT = /^(e|ex|exempt)$/i;
const NUMBER = /^\d+(\.\d+)?$/;

/** Read a cell's text against the assessment's maximum, refusing (never
 *  rounding or dropping) anything that isn't a valid mark. */
export function parseCell(text: string, maxMarks: number): ParsedCell {
  const value = text.trim();
  if (value === "") return { status: null, score: null };
  if (ABSENT.test(value)) return { status: "absent", score: null };
  if (EXEMPT.test(value)) return { status: "exempt", score: null };
  if (/^-\s*\d/.test(value)) return { status: "scored", score: null, error: "A mark can't be negative." };
  if (!NUMBER.test(value))
    return { status: "scored", score: null, error: "Enter a mark, ABS for absent or EX for exempt." };
  const decimals = value.split(".")[1]?.length ?? 0;
  if (decimals > 2) return { status: "scored", score: null, error: "A mark has at most 2 decimal places." };
  const score = Number(value);
  if (score > maxMarks)
    return { status: "scored", score: null, error: `A mark can't be above ${formatMark(maxMarks)}.` };
  return { status: "scored", score };
}

/** The text a saved score shows in its cell. */
export function cellText(cell: ScoreCell | undefined): string {
  if (!cell) return "";
  if (cell.status === "scored") return formatMark(cell.score);
  return SCORE_STATUS_SHORT[cell.status];
}

function sameAsSaved(parsed: ParsedCell, saved: ScoreCell | undefined): boolean {
  if (parsed.error) return false;
  if (!saved) return parsed.status === null;
  if (parsed.status !== saved.status) return false;
  return saved.status !== "scored" || parsed.score === saved.score;
}

type Drafts = Record<string, Record<string, string>>;

function draftsFrom(sheet: Sheet): Drafts {
  const out: Drafts = {};
  for (const s of sheet.students) {
    out[s.id] = {};
    for (const a of sheet.assessments) out[s.id][a.id] = cellText(s.scores[a.id]);
  }
  return out;
}

/** Group the columns: class score first, then exam score (as the result reads). */
function groupColumns(columns: SheetColumn[]): { component: Component; columns: SheetColumn[] }[] {
  return (["class_score", "exam"] as Component[])
    .map((component) => ({ component, columns: columns.filter((c) => c.component === component) }))
    .filter((g) => g.columns.length > 0);
}

/** Server errors keyed `scores.{i}.<field>` land on the cell sent at `i`;
 *  everything else goes in the banner. */
export function splitSaveErrors(
  err: unknown,
  sent: ScoreInput[],
): { cells: Record<string, string>; banner: string[] } {
  const fields = fieldErrorsFrom(err);
  const cells: Record<string, string> = {};
  const banner: string[] = [];
  for (const [key, message] of Object.entries(fields)) {
    const m = /^scores\.(\d+)(\.\w+)?$/.exec(key);
    const input = m ? sent[Number(m[1])] : undefined;
    if (input) cells[`${input.student_id}:${input.assessment_id}`] = message;
    else if (!banner.includes(message)) banner.push(message);
  }
  if (Object.keys(fields).length === 0) {
    const text = formErrorFrom(err, "Couldn't save the scores.");
    if (text) banner.push(text);
  }
  return { cells, banner };
}

// ── The page ──────────────────────────────────────────────────────────────────

function ScoreSheetInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("exams");
  const queryClient = useQueryClient();
  const [dirty, setDirty] = useState(false);
  const [version, setVersion] = useState(0);
  const { guard, dialog } = useUnsavedChanges(dirty);

  const anyClass = perms.has("any_class");
  const mine = filters.mine === "1" || (filters.mine === "" && !anyClass);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const termId = filters.term_id || (years ? defaultTermId(years) : "");
  const termOpts = useMemo(() => termOptions(years ?? []), [years]);

  const optionParams = { term_id: termId, mine };
  const { data: options } = useQuery({
    queryKey: queryKeys.exams.classSubjects(optionParams),
    queryFn: () => listClassSubjectOptions(optionParams),
    enabled: Boolean(termId),
  });

  const key: SheetKey = { class_subject_id: filters.class_subject_id, term_id: termId };
  const {
    data: sheet,
    error,
    isLoading,
  } = useQuery({
    queryKey: queryKeys.exams.sheet(key.class_subject_id, key.term_id),
    queryFn: () => getSheet(key),
    enabled: Boolean(key.class_subject_id && key.term_id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const subjectOptions = useMemo(() => {
    const opts = (options ?? []).map((o) => ({
      value: o.id,
      label: o.can_score ? o.name : `${o.name} (view only)`,
    }));
    // A link can open a subject the list doesn't offer (another teacher's,
    // with "My subjects" on): keep it visible rather than blank.
    if (sheet && !opts.some((o) => o.value === sheet.class_subject_id))
      opts.unshift({
        value: sheet.class_subject_id,
        label: `${sheet.school_class.name} · ${sheet.subject.name}`,
      });
    return opts;
  }, [options, sheet]);

  const change = (patch: Partial<typeof FILTER_DEFAULTS>) =>
    guard(() => {
      setDirty(false);
      setFilters(patch);
    });

  const onSaved = (saved: Sheet) => {
    queryClient.setQueryData(queryKeys.exams.sheet(saved.class_subject_id, saved.term.id), saved);
    // Assessment progress, the dashboard, broadsheets and reports all moved.
    queryClient.invalidateQueries({
      queryKey: queryKeys.exams.all(),
      predicate: (q) => q.queryKey[1] !== "sheet",
    });
    setDirty(false);
    setVersion((v) => v + 1);
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: "Exams", href: "/exams" }]}
        title={sheet ? `Scores · ${sheet.school_class.name} · ${sheet.subject.name}` : "Score sheets"}
        status={
          sheet?.locked ? (
            <StatusPill tone="warn">Locked</StatusPill>
          ) : sheet?.is_elective ? (
            <StatusPill tone="info">Elective</StatusPill>
          ) : undefined
        }
      />
      <div className="flex shrink-0 flex-wrap items-end gap-3 border-b border-border bg-card px-6 py-3">
        <div className="flex w-full flex-col gap-1 sm:w-64">
          <label htmlFor="scores-term" className="text-[13px] text-foreground">
            Term
          </label>
          <SearchableSelect
            id="scores-term"
            value={termId}
            onChange={(id) => change({ term_id: id, class_subject_id: "" })}
            options={termOpts}
            placeholder={years && years.length === 0 ? "No academic years yet" : "Pick a term"}
            searchPlaceholder="Search terms…"
          />
        </div>
        <div className="flex w-full flex-col gap-1 sm:w-80">
          <label htmlFor="scores-subject" className="text-[13px] text-foreground">
            Class subject
          </label>
          <SearchableSelect
            id="scores-subject"
            value={filters.class_subject_id}
            onChange={(id) => change({ class_subject_id: id })}
            options={subjectOptions}
            placeholder={termId ? "Pick a class subject" : "Pick a term first"}
            searchPlaceholder="Search classes and subjects…"
            disabled={!termId}
          />
        </div>
        <label className="flex items-center gap-2 pb-2 text-[13px] text-foreground">
          <input
            type="checkbox"
            checked={mine}
            onChange={(e) => change({ mine: e.target.checked === !anyClass ? "" : e.target.checked ? "1" : "0" })}
            className="size-3.5"
          />
          My subjects only
        </label>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {!filters.class_subject_id ? (
          <EmptyState
            title="Pick a term and a class subject to enter its scores."
            hint={
              options && options.length === 0
                ? mine
                  ? "You don't teach any class subject in this term. Untick \"My subjects only\" to see the others."
                  : "No class has subjects in this term's academic year yet."
                : undefined
            }
          />
        ) : isNotFound(error) ? (
          <RecordNotFound listHref="/exams/scores" listLabel="Score sheets" what="class subject or term" />
        ) : error && !sheet ? (
          <div className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the score sheet.")}
          </div>
        ) : isLoading || !sheet ? (
          <div className="p-6">
            <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
          </div>
        ) : (
          <SheetGrid
            key={`${sheet.class_subject_id}-${sheet.term.id}-${version}`}
            sheet={sheet}
            onDirtyChange={setDirty}
            onSaved={onSaved}
            onReload={() => {
              queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
              setVersion((v) => v + 1);
            }}
          />
        )}
      </div>
      {dialog}
    </div>
  );
}

// ── The grid ──────────────────────────────────────────────────────────────────

export function SheetGrid({
  sheet,
  onDirtyChange,
  onSaved,
  onReload,
}: {
  sheet: Sheet;
  onDirtyChange: (dirty: boolean) => void;
  onSaved: (saved: Sheet) => void;
  onReload: () => void;
}) {
  const perms = useAppPermissions("exams");
  const offline = useOfflineState();
  const queuedOffline = offline.outbox.some(
    (e) => e.id === scoresEntryId(sheet.class_subject_id, sheet.term.id),
  );
  const editable = sheet.can_edit && !sheet.locked && perms.canUpdate;
  const original = useMemo(() => draftsFrom(sheet), [sheet]);
  const [drafts, setDrafts] = useState<Drafts>(original);
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [banner, setBanner] = useState<string[]>([]);
  const [importOpen, setImportOpen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const gridRef = useRef<HTMLDivElement>(null);

  const key: SheetKey = { class_subject_id: sheet.class_subject_id, term_id: sheet.term.id };
  const groups = useMemo(() => groupColumns(sheet.assessments), [sheet.assessments]);
  const columns = useMemo(() => groups.flatMap((g) => g.columns), [groups]);
  const maxOf = useMemo(() => new Map(columns.map((c) => [c.id, c.max_marks])), [columns]);
  const activeStudents = sheet.students.filter((s) => s.in_class);
  const staleStudents = sheet.students.filter((s) => !s.in_class);

  // Each cell read against its maximum, once per change.
  const parsed = useMemo(() => {
    const out: Record<string, Record<string, ParsedCell>> = {};
    for (const s of activeStudents) {
      out[s.id] = {};
      for (const c of columns) out[s.id][c.id] = parseCell(drafts[s.id]?.[c.id] ?? "", c.max_marks);
    }
    return out;
  }, [drafts, activeStudents, columns]);

  const changes: ScoreInput[] = [];
  let invalid = 0;
  for (const s of activeStudents) {
    for (const c of columns) {
      const p = parsed[s.id][c.id];
      if (p.error) {
        invalid += 1;
        continue;
      }
      const saved = s.scores[c.id];
      if (sameAsSaved(p, saved)) continue;
      changes.push({
        assessment_id: c.id,
        student_id: s.id,
        status: p.status,
        score: p.status === "scored" ? p.score : null,
        // A cleared score takes its remark with it; any other keeps it.
        remark: p.status === null ? null : (saved?.remark ?? null),
      });
    }
  }
  const dirty = changes.length > 0 || invalid > 0;

  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);

  const setCell = (studentId: string, assessmentId: string, text: string) => {
    setDrafts((prev) => ({ ...prev, [studentId]: { ...prev[studentId], [assessmentId]: text } }));
    setServerErrors((prev) => {
      const k = `${studentId}:${assessmentId}`;
      if (!(k in prev)) return prev;
      const next = { ...prev };
      delete next[k];
      return next;
    });
  };

  const mutation = useMutation({
    mutationFn: (scores: ScoreInput[]) => saveSheet(key, scores),
    onSuccess: (saved, sent) => {
      setServerErrors({});
      setBanner([]);
      toast(`Saved ${sent.length} score${sent.length === 1 ? "" : "s"}`);
      onSaved(saved);
    },
    onError: (err, sent) => {
      const split = splitSaveErrors(err, sent);
      setServerErrors(split.cells);
      setBanner(split.banner);
    },
  });

  const save = () => {
    if (invalid > 0 || changes.length === 0) return;
    mutation.mutate(changes);
  };

  const discard = () => {
    setDrafts(original);
    setServerErrors({});
    setBanner([]);
  };

  const exportXlsx = async () => {
    setExporting(true);
    setBanner([]);
    try {
      const blob = await exportSheet(key);
      saveBlob(
        blob,
        `${fileSlug(sheet.school_class.name, sheet.subject.name, sheet.term.name)}-scores.xlsx`,
      );
    } catch (err) {
      setBanner([formErrorFrom(err, "Couldn't export the scores.") ?? "Couldn't export the scores."]);
    } finally {
      setExporting(false);
    }
  };

  /** Enter (or Shift+Enter) moves down (or up) the column. */
  const onCellKey = (e: React.KeyboardEvent<HTMLInputElement>, row: number, col: number) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const next = gridRef.current?.querySelector<HTMLInputElement>(
      `input[data-cell="${row + (e.shiftKey ? -1 : 1)}-${col}"]`,
    );
    next?.focus();
    next?.select();
  };

  const saveTitle = !editable
    ? (sheet.read_only_reason ?? "You can view these scores but not change them.")
    : mutation.isPending
      ? "Saving…"
      : invalid > 0
        ? `Fix the ${invalid} cell${invalid === 1 ? "" : "s"} marked in red first`
        : changes.length === 0
          ? "Nothing has changed yet"
          : undefined;

  const canAddAssessment = editable && perms.canCreate;
  const newAssessmentHref = `/exams/assessments/new?class_subject_id=${sheet.class_subject_id}&term_id=${sheet.term.id}`;
  const weightOf = (c: Component) => (c === "class_score" ? sheet.class_score_weight : sheet.exam_weight);
  const resultCols = 5;

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border px-6 py-3 text-sm">
        <span className="text-muted-foreground">
          {sheet.term.name}, {sheet.academic_year.name}
          {sheet.teacher ? ` · ${sheet.teacher.name}` : ""}
          {sheet.scale ? ` · graded on ${sheet.scale.name}` : " · no grading scale"}
        </span>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {canAddAssessment && (
            <Link
              href={newAssessmentHref}
              className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70"
            >
              <Plus className="size-3.5" aria-hidden="true" />
              Add assessment
            </Link>
          )}
          <GhostButton
            onClick={() => void exportXlsx()}
            disabled={exporting || sheet.assessments.length === 0}
            title={sheet.assessments.length === 0 ? "There are no assessments to export yet" : undefined}
          >
            <Download className="size-3.5" aria-hidden="true" />
            {exporting ? "Exporting…" : "Export XLSX"}
          </GhostButton>
          {editable && (
            <GhostButton
              onClick={() => setImportOpen(true)}
              disabled={dirty || sheet.assessments.length === 0}
              title={
                dirty
                  ? "Save or discard your changes first"
                  : sheet.assessments.length === 0
                    ? "Add an assessment first"
                    : undefined
              }
            >
              <Upload className="size-3.5" aria-hidden="true" />
              Import
            </GhostButton>
          )}
          {editable && (
            <GhostButton onClick={discard} disabled={!dirty} title={!dirty ? "Nothing has changed yet" : undefined}>
              Discard
            </GhostButton>
          )}
          <PrimaryButton onClick={save} disabled={saveTitle !== undefined} title={saveTitle}>
            {mutation.isPending ? "Saving…" : "Save scores"}
          </PrimaryButton>
        </div>
      </div>

      {queuedOffline && (
        <div
          role="note"
          className="mx-6 mt-4 rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm text-foreground"
        >
          Score changes for this sheet are saved on this device and not sent yet.{" "}
          <Link
            href={`/offline/scores/sheet?cs=${encodeURIComponent(sheet.class_subject_id)}&term=${encodeURIComponent(sheet.term.id)}`}
            className="font-medium text-primary underline-offset-2 hover:underline"
          >
            See them
          </Link>
        </div>
      )}
      {!editable && (
        <div
          role="status"
          className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
        >
          {sheet.read_only_reason ??
            (sheet.locked
              ? `Term reports for ${sheet.school_class.name} are published. Reopen them to change scores.`
              : "You can view these scores but not change them.")}
        </div>
      )}
      {banner.length > 0 && (
        <div
          role="alert"
          className="mx-6 mt-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
        >
          {banner.length === 1 ? (
            banner[0]
          ) : (
            <ul className="list-disc space-y-0.5 pl-5">
              {banner.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      {sheet.assessments.length === 0 ? (
        <EmptyState
          title={`${sheet.subject.name} has no assessments in ${sheet.term.name} yet.`}
          hint={
            canAddAssessment ? (
              <Link href={newAssessmentHref} className="text-primary underline-offset-2 hover:underline">
                Add the first assessment
              </Link>
            ) : (
              "Scores are entered once a teacher adds an assessment."
            )
          }
        />
      ) : (
        <>
          <p className="px-6 pt-4 text-xs text-muted-foreground">
            Type a mark, <strong>ABS</strong> for absent (counts as 0) or <strong>EX</strong> for exempt
            (left out). Blank means not entered. Enter moves down the column. When a subject has nothing
            counted in one part yet, the other part carries the whole result.
          </p>
          <div ref={gridRef} className="overflow-x-auto px-6 py-4">
            <table className="w-full min-w-[720px] border-separate border-spacing-0 text-sm">
              <thead>
                <tr className="bg-muted/40">
                  <th
                    rowSpan={2}
                    className="sticky left-0 z-10 border-b border-border bg-muted px-3 py-2 text-left text-[13px] font-normal text-muted-foreground"
                  >
                    Student
                  </th>
                  {groups.map((g) => (
                    <th
                      key={g.component}
                      colSpan={g.columns.length}
                      className="border-b border-l border-border px-3 py-1.5 text-center text-[13px] font-medium text-foreground"
                    >
                      {COMPONENT_LABELS[g.component]} ({weightOf(g.component)}%)
                    </th>
                  ))}
                  <th
                    colSpan={resultCols}
                    className="border-b border-l border-border px-3 py-1.5 text-center text-[13px] font-medium text-foreground"
                    title="Worked out by the server from the saved scores"
                  >
                    Result {dirty && <span className="font-normal text-muted-foreground">(as saved)</span>}
                  </th>
                </tr>
                <tr className="bg-muted/40">
                  {columns.map((c, i) => (
                    <th
                      key={c.id}
                      className={cn(
                        "border-b border-border px-2 py-1.5 text-left text-[12px] font-normal text-muted-foreground",
                        (i === 0 || columns[i - 1].component !== c.component) && "border-l",
                      )}
                    >
                      <Link
                        href={`/exams/assessments/${c.id}`}
                        className="block max-w-[9rem] truncate text-foreground underline-offset-2 hover:underline"
                        title={`${c.name} · ${c.type.name}`}
                      >
                        {c.name}
                      </Link>
                      <span className="tabular-nums">out of {formatMark(c.max_marks)}</span>
                    </th>
                  ))}
                  {["Class", "Exam", "Total", "Grade", "Pos."].map((label, i) => (
                    <th
                      key={label}
                      className={cn(
                        "border-b border-border px-2 py-1.5 text-right text-[12px] font-normal text-muted-foreground",
                        i === 0 && "border-l",
                      )}
                    >
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {activeStudents.map((s, row) => {
                  const rowDirty = columns.some((c) => !sameAsSaved(parsed[s.id][c.id], s.scores[c.id]));
                  return (
                    <tr key={s.id} data-testid={`row-${s.id}`} className="align-top">
                      <td className="sticky left-0 z-10 max-w-[14rem] border-b border-border bg-card px-3 py-1.5">
                        <span className="block truncate font-medium" title={s.full_name}>
                          {s.full_name}
                        </span>
                        <span className="font-mono text-[11px] text-muted-foreground">{s.student_number}</span>
                      </td>
                      {columns.map((c, col) => {
                        const p = parsed[s.id][c.id];
                        const message = p.error ?? serverErrors[`${s.id}:${c.id}`];
                        return (
                          <td
                            key={c.id}
                            className={cn(
                              "border-b border-border px-1.5 py-1",
                              (col === 0 || columns[col - 1].component !== c.component) && "border-l",
                            )}
                          >
                            <ScoreInputCell
                              value={drafts[s.id]?.[c.id] ?? ""}
                              row={row}
                              col={col}
                              maxMarks={maxOf.get(c.id) ?? 0}
                              label={`${c.name} for ${s.full_name}`}
                              disabled={!editable}
                              invalid={Boolean(message)}
                              changed={!sameAsSaved(p, s.scores[c.id])}
                              onChange={(text) => setCell(s.id, c.id, text)}
                              onKeyDown={(e) => onCellKey(e, row, col)}
                            />
                            {message && (
                              <p className="mt-0.5 max-w-[9rem] text-[11px] leading-tight text-destructive">
                                {message}
                              </p>
                            )}
                          </td>
                        );
                      })}
                      <ResultCells result={s.result} muted={rowDirty} />
                    </tr>
                  );
                })}
                {staleStudents.map((s) => (
                  <tr key={s.id} data-testid={`row-${s.id}`} className="bg-muted/30 align-top text-muted-foreground">
                    <td className="sticky left-0 z-10 max-w-[14rem] border-b border-border bg-muted px-3 py-1.5">
                      <span className="block truncate" title={s.full_name}>
                        {s.full_name}
                      </span>
                      <span className="text-[11px]">No longer takes this subject; left out of results.</span>
                    </td>
                    {columns.map((c, col) => (
                      <td
                        key={c.id}
                        className={cn(
                          "border-b border-border px-3 py-1.5 tabular-nums",
                          (col === 0 || columns[col - 1].component !== c.component) && "border-l",
                        )}
                      >
                        {cellText(s.scores[c.id]) || "—"}
                      </td>
                    ))}
                    <td colSpan={resultCols} className="border-b border-l border-border px-3 py-1.5" />
                  </tr>
                ))}
                {sheet.students.length === 0 && (
                  <tr>
                    <td
                      colSpan={columns.length + resultCols + 1}
                      className="px-3 py-6 text-center text-muted-foreground"
                    >
                      {sheet.is_elective
                        ? `No students take ${sheet.subject.name} in ${sheet.school_class.name}. Choose them on the class's Electives panel.`
                        : `There are no students in ${sheet.school_class.name} this term.`}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      {importOpen && (
        <ScoreImportDialog
          sheetKey={key}
          title={`${sheet.school_class.name} · ${sheet.subject.name} · ${sheet.term.name}`}
          onClose={() => setImportOpen(false)}
          onImported={() => {
            setImportOpen(false);
            onReload();
          }}
        />
      )}
    </div>
  );
}

function ResultCells({ result, muted }: { result: Sheet["students"][number]["result"]; muted: boolean }) {
  const cls = cn("border-b border-border px-2 py-1.5 text-right tabular-nums", muted && "text-muted-foreground");
  return (
    <>
      <td className={cn(cls, "border-l")}>{formatMark(result.class_score)}</td>
      <td className={cls}>{formatMark(result.exam_score)}</td>
      <td className={cn(cls, "font-medium")}>{formatMark(result.total)}</td>
      <td className={cls} title={result.interpretation ?? undefined}>
        {result.grade ?? "—"}
      </td>
      <td className={cls}>{ordinal(result.position)}</td>
    </>
  );
}

function ScoreInputCell({
  value,
  row,
  col,
  maxMarks,
  label,
  disabled,
  invalid,
  changed,
  onChange,
  onKeyDown,
}: {
  value: string;
  row: number;
  col: number;
  maxMarks: number;
  label: string;
  disabled: boolean;
  invalid: boolean;
  changed: boolean;
  onChange: (text: string) => void;
  onKeyDown: (e: React.KeyboardEvent<HTMLInputElement>) => void;
}) {
  return (
    <div className="flex items-center gap-0.5">
      <input
        type="text"
        inputMode="decimal"
        data-cell={`${row}-${col}`}
        aria-label={label}
        aria-invalid={invalid || undefined}
        title={`A mark from 0 to ${formatMark(maxMarks)}, ABS or EX`}
        maxLength={10}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        className={cn(
          "h-8 w-16 rounded-md border bg-muted/70 px-2 text-right text-sm tabular-nums focus:border-ring focus:outline-none disabled:opacity-70",
          invalid ? "border-destructive" : changed ? "border-primary/50 bg-primary/5" : "border-transparent",
        )}
      />
      {!disabled && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label={`More for ${label}`}
              title="Absent, exempt or clear"
              className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
            >
              <MoreHorizontal className="size-3.5" aria-hidden="true" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={() => onChange(SCORE_STATUS_SHORT.absent)}>
              Absent (counts as 0)
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => onChange(SCORE_STATUS_SHORT.exempt)}>
              Exempt (left out)
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => onChange("")}>Clear</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}

export function ScoreSheetContent() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <ScoreSheetInner />
    </PermissionGate>
  );
}
