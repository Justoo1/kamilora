"use client";

/**
 * One score sheet kept on this device (`/offline/scores/sheet?cs=&term=`):
 * students against assessments, entered with no connection.
 *
 * Each cell shows the change saved on this device if there is one (marked
 * "not sent"), else the downloaded score. A cell is read exactly as on the
 * online sheet: a mark from 0 to the assessment's maximum with at most 2
 * decimals, ABS (absent, counts as 0), EX (exempt) or blank; the menu beside
 * it sets those and the remark. Edits stay on the page until "Save on this
 * device" puts the changed cells in the queue; they are sent at the next
 * sync. The result columns are the downloaded ones: the server works them
 * out again when the scores are sent.
 *
 * What the server sent back is settled here too: scores changed by someone
 * else first (pick mine or theirs per cell), scores refused (correct and
 * save again), scores locked (export or discard on the Offline home).
 */

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMemo, useRef, useState } from "react";
import { MoreHorizontal } from "lucide-react";

import { EmptyState, GhostButton, PageHeader, PrimaryButton, StatusPill } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useSettings } from "@/context/settings-context";
import {
  COMPONENT_LABELS,
  SCORE_STATUS_SHORT,
  formatMark,
  ordinal,
  type Component,
  type Sheet,
  type SheetColumn,
} from "@/lib/exams";
import {
  NEEDS_ATTENTION,
  OUTBOX_STATE_LABELS,
  cellKey,
  discardEntry,
  saveScoreCells,
  scoresEntryId,
  type OutboxSummary,
} from "@/lib/offline/outbox";
import type { ScoresChange } from "@/lib/offline/types";
import { useOfflineBundle, useOutboxEntry } from "@/lib/offline/use-bundle";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";

import {
  describeCell,
  downloadedCell,
  draftOf,
  readDraft,
  sameValue,
  shownCell,
  type CellDraft,
  type CellValue,
} from "./cells";
import { ConflictPanel } from "./ConflictPanel";
import { RemarkDialog } from "./RemarkDialog";

const LIST_HREF = "/offline/scores";

function groupColumns(columns: SheetColumn[]): { component: Component; columns: SheetColumn[] }[] {
  return (["class_score", "exam"] as Component[])
    .map((component) => ({ component, columns: columns.filter((c) => c.component === component) }))
    .filter((g) => g.columns.length > 0);
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function Spinner() {
  return (
    <div className="flex justify-center py-16">
      <span
        className="size-6 animate-spin rounded-full border-2 border-primary/30 border-t-primary"
        aria-label="Loading"
      />
    </div>
  );
}

export function OfflineScoreSheet() {
  const params = useSearchParams();
  const classSubjectId = params.get("cs") ?? "";
  const termId = params.get("term") ?? "";
  const entryId = classSubjectId && termId ? scoresEntryId(classSubjectId, termId) : null;
  const bundle = useOfflineBundle("exams");
  const entry = useOutboxEntry<ScoresChange>(entryId);

  if (bundle.loading || entry.loading) return <Spinner />;
  const problem = bundle.error ?? entry.error;
  if (problem)
    return (
      <div role="alert" className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        {problem}
      </div>
    );

  const sheet = bundle.data?.sheets.find(
    (s) => s.class_subject_id === classSubjectId && s.term.id === termId,
  );
  if (!sheet) {
    if (entry.data)
      return (
        <div className="flex flex-col">
          <PageHeader
            crumbs={[{ label: "Score sheets", href: LIST_HREF }]}
            title={`${entry.data.change.className} · ${entry.data.change.subject}`}
          />
          <EmptyState
            title="This score sheet is no longer kept on this device"
            hint={
              <>
                {plural(Object.keys(entry.data.change.cells).length, "score change")} for{" "}
                {entry.data.change.termName} are still waiting. Export or discard them on the{" "}
                <Link href="/offline" className="text-primary underline-offset-2 hover:underline">
                  Offline home
                </Link>
                .
              </>
            }
          />
        </div>
      );
    return <RecordNotFound listHref={LIST_HREF} listLabel="Score sheets" what="score sheet" />;
  }

  return (
    <SheetEditor
      sheet={sheet}
      generatedAt={bundle.data?.generated_at ?? null}
      queued={entry.data}
    />
  );
}

// ── The editor ────────────────────────────────────────────────────────────────

interface Change {
  assessmentId: string;
  studentId: string;
  value: CellValue;
}

function SheetEditor({
  sheet,
  generatedAt,
  queued,
}: {
  sheet: Sheet;
  generatedAt: string | null;
  queued: { summary: OutboxSummary; change: ScoresChange } | null;
}) {
  const { formatDateTime } = useSettings();
  const [overrides, setOverrides] = useState<Record<string, CellDraft>>({});
  // After a save the edits stay on screen until the saved copy has been read
  // back from the device (a new `queued`), so the old values never flash.
  const [savedFrom, setSavedFrom] = useState<{ queued: typeof queued } | null>(null);
  if (savedFrom && savedFrom.queued !== queued) {
    setSavedFrom(null);
    setOverrides({});
  }
  const settling = savedFrom !== null;
  const [remarkFor, setRemarkFor] = useState<{ key: string; label: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [discardOpen, setDiscardOpen] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const [discardError, setDiscardError] = useState<string | null>(null);
  const gridRef = useRef<HTMLDivElement>(null);

  const state = queued?.summary.state ?? null;
  const change = queued?.change ?? null;
  const queuedCount = change ? Object.keys(change.cells).length : 0;
  const editable = sheet.can_edit && !sheet.locked && state !== "locked";

  const groups = useMemo(() => groupColumns(sheet.assessments), [sheet.assessments]);
  const columns = useMemo(() => groups.flatMap((g) => g.columns), [groups]);
  const activeStudents = sheet.students.filter((s) => s.in_class);
  const staleStudents = sheet.students.filter((s) => !s.in_class);

  // Every editable cell: what is shown, what is typed, how it reads.
  const cells = new Map<
    string,
    { shown: CellValue; queued: boolean; draft: CellDraft; error?: string; value: CellValue; changed: boolean }
  >();
  const changes: Change[] = [];
  let invalid = 0;
  for (const s of activeStudents) {
    for (const c of columns) {
      const key = cellKey(c.id, s.id);
      const shown = shownCell(sheet, change, c.id, s.id);
      const draft = overrides[key] ?? draftOf(shown.value);
      const read = readDraft(draft, c.max_marks);
      const changed = !read.error && !sameValue(read.value, shown.value);
      if (read.error) invalid += 1;
      if (changed) changes.push({ assessmentId: c.id, studentId: s.id, value: read.value });
      cells.set(key, { shown: shown.value, queued: shown.queued, draft, error: read.error, value: read.value, changed });
    }
  }
  const dirty = editable && !settling && (changes.length > 0 || invalid > 0);
  const { dialog } = useUnsavedChanges(dirty && !saving);

  const setDraft = (key: string, patch: Partial<CellDraft>) => {
    const current = cells.get(key);
    if (!current) return;
    setOverrides((prev) => ({ ...prev, [key]: { ...(prev[key] ?? current.draft), ...patch } }));
    setSavedFrom(null);
    setSaveError(null);
  };

  const save = async () => {
    if (!editable || invalid > 0 || changes.length === 0) return;
    setSaving(true);
    setSaveError(null);
    try {
      await saveScoreCells(
        {
          classSubjectId: sheet.class_subject_id,
          termId: sheet.term.id,
          classId: sheet.school_class.id,
          className: sheet.school_class.name,
          subject: sheet.subject.name,
          termName: sheet.term.name,
        },
        changes.map((c) => ({
          assessment_id: c.assessmentId,
          student_id: c.studentId,
          status: c.value?.status ?? null,
          score: c.value?.status === "scored" ? c.value.score : null,
          remark: c.value?.remark ?? null,
        })),
        (assessmentId, studentId) => downloadedCell(sheet, assessmentId, studentId),
      );
      setSavedFrom({ queued });
      toast(`Saved on this device: ${plural(changes.length, "score change")}`);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Couldn't save on this device.");
    } finally {
      setSaving(false);
    }
  };

  const discardQueued = async () => {
    if (!queued) return;
    setDiscarding(true);
    setDiscardError(null);
    try {
      await discardEntry(queued.summary.id);
      setDiscardOpen(false);
      toast(`Discarded ${plural(queuedCount, "score change")}`);
    } catch (err) {
      setDiscardError(err instanceof Error ? err.message : "Couldn't discard the changes.");
    } finally {
      setDiscarding(false);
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

  const readOnlyReason =
    state === "locked"
      ? "The scores waiting on this device can't be sent: the term reports are published."
      : sheet.read_only_reason ??
        (sheet.locked
          ? `Term reports for ${sheet.school_class.name} are published. Reopen them to change scores.`
          : "You can view these scores but not change them.");

  const saveTitle = !editable
    ? readOnlyReason
    : saving
      ? "Saving…"
      : invalid > 0
        ? `Fix the ${plural(invalid, "cell")} marked in red first`
        : changes.length === 0
          ? "Nothing has changed yet"
          : undefined;

  const weightOf = (c: Component) => (c === "class_score" ? sheet.class_score_weight : sheet.exam_weight);
  const resultCols = 5;
  const remarkCell = remarkFor ? cells.get(remarkFor.key) : undefined;

  return (
    <div className="flex flex-col">
      <PageHeader
        crumbs={[{ label: "Score sheets", href: LIST_HREF }]}
        title={`${sheet.school_class.name} · ${sheet.subject.name}`}
        status={
          sheet.locked || state === "locked" ? (
            <StatusPill tone="warn">Locked</StatusPill>
          ) : !sheet.can_edit ? (
            <StatusPill>View only</StatusPill>
          ) : sheet.is_elective ? (
            <StatusPill tone="info">Elective</StatusPill>
          ) : undefined
        }
      />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border px-6 py-3 text-sm">
        <span className="min-w-0 text-muted-foreground">
          {sheet.term.name}, {sheet.academic_year.name}
          {sheet.teacher ? ` · ${sheet.teacher.name}` : ""}
          {generatedAt ? ` · downloaded ${formatDateTime(generatedAt)}` : ""}
        </span>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {editable && (
            <GhostButton
              onClick={() => {
                setOverrides({});
                setSaveError(null);
              }}
              disabled={!dirty || saving}
              title={!dirty ? "Nothing has changed yet" : "Put back what was shown before your edits"}
            >
              Undo edits
            </GhostButton>
          )}
          {queued && (
            <GhostButton
              onClick={() => {
                setDiscardError(null);
                setDiscardOpen(true);
              }}
            >
              Discard changes
            </GhostButton>
          )}
          <PrimaryButton onClick={() => void save()} disabled={saveTitle !== undefined} title={saveTitle}>
            {saving ? "Saving…" : "Save on this device"}
          </PrimaryButton>
        </div>
      </div>

      <div
        role="note"
        className="mx-6 mt-4 rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm text-foreground"
      >
        Scores you save here are kept on this device and sent automatically when it&apos;s connected.
        {queued && (
          <>
            {" "}
            <strong className="font-medium">
              {plural(queuedCount, "score change")} not sent yet
            </strong>{" "}
            <StatusPill tone={state && NEEDS_ATTENTION.has(state) ? "warn" : "info"}>
              {OUTBOX_STATE_LABELS[queued.summary.state]}
            </StatusPill>
          </>
        )}
      </div>

      {state === "locked" && (
        <div role="alert" className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
          {change?.problem ?? "The term reports are published, so these scores can't be changed."} Export or
          discard the changes on the{" "}
          <Link href="/offline" className="font-medium underline">
            Offline home
          </Link>
          .
        </div>
      )}
      {state === "refused" && (
        <div role="alert" className="mx-6 mt-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {change?.problem ?? "The server didn't accept these scores."}{" "}
          {editable
            ? "Correct the scores below and save them again to send them, or discard the changes."
            : "Discard the changes, or export them on the Offline home."}
        </div>
      )}
      {state === "waiting_network" && change?.problem && (
        <div role="status" className="mx-6 mt-4 rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
          {change.problem}
        </div>
      )}
      {state === "conflict" && queued && change?.conflicts && change.conflicts.length > 0 && (
        <ConflictPanel key={queued.summary.updatedAt} entryId={queued.summary.id} conflicts={change.conflicts} />
      )}
      {!editable && state !== "locked" && (
        <div role="status" className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
          {readOnlyReason}
        </div>
      )}
      {saveError && (
        <div role="alert" className="mx-6 mt-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {saveError}
        </div>
      )}
      {editable && invalid > 0 && (
        <p className="mx-6 mt-4 text-sm text-destructive">
          {`${plural(invalid, "cell")} can't be saved as typed. Each problem is shown under its cell.`}
        </p>
      )}

      {sheet.assessments.length === 0 ? (
        <EmptyState
          title={`${sheet.subject.name} has no assessments in ${sheet.term.name} yet.`}
          hint="Assessments are added while connected. Download again after one is added to enter its scores here."
        />
      ) : (
        <>
          <p className="px-6 pt-4 text-xs text-muted-foreground">
            Type a mark, <strong>ABS</strong> for absent (counts as 0) or <strong>EX</strong> for exempt (left
            out). Blank means not entered. Enter moves down the column. The menu beside a cell adds a remark.
            The result columns are as downloaded: they are worked out again when the scores are sent.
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
                    title="As downloaded. Worked out again by the server when the scores are sent."
                  >
                    Result <span className="font-normal text-muted-foreground">(as downloaded)</span>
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
                      <span className="block max-w-[9rem] truncate text-foreground" title={`${c.name} · ${c.type.name}`}>
                        {c.name}
                      </span>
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
                  const rowChanged = columns.some((c) => {
                    const cell = cells.get(cellKey(c.id, s.id));
                    return cell?.queued || cell?.changed;
                  });
                  return (
                    <tr key={s.id} data-testid={`row-${s.id}`} className="align-top">
                      <td className="sticky left-0 z-10 max-w-[14rem] border-b border-border bg-card px-3 py-1.5">
                        <span className="block truncate font-medium" title={s.full_name}>
                          {s.full_name}
                        </span>
                        <span className="font-mono text-[11px] text-muted-foreground">{s.student_number}</span>
                      </td>
                      {columns.map((c, col) => {
                        const key = cellKey(c.id, s.id);
                        const cell = cells.get(key)!;
                        const label = `${c.name} for ${s.full_name}`;
                        return (
                          <td
                            key={c.id}
                            data-testid={`cell-${key}`}
                            className={cn(
                              "border-b border-border px-1.5 py-1",
                              (col === 0 || columns[col - 1].component !== c.component) && "border-l",
                            )}
                          >
                            <CellInput
                              value={cell.draft.text}
                              row={row}
                              col={col}
                              maxMarks={c.max_marks}
                              label={label}
                              disabled={!editable || saving}
                              invalid={Boolean(cell.error)}
                              changed={cell.changed}
                              canRemark={cell.value !== null && !cell.error}
                              onChange={(text) => setDraft(key, { text })}
                              onRemark={() => setRemarkFor({ key, label })}
                              onKeyDown={(e) => onCellKey(e, row, col)}
                            />
                            {cell.draft.remark && cell.draft.text.trim() !== "" && (
                              <p
                                className="mt-0.5 max-w-[9rem] truncate text-[11px] italic text-muted-foreground"
                                title={cell.draft.remark}
                              >
                                {cell.draft.remark}
                              </p>
                            )}
                            {cell.queued && (
                              <p
                                className="mt-0.5 text-[11px] font-medium text-amber-700 dark:text-amber-400"
                                title={`Saved on this device, not sent yet (was ${describeCell(downloadedCell(sheet, c.id, s.id))})`}
                              >
                                not sent
                              </p>
                            )}
                            {cell.error && (
                              <p className="mt-0.5 max-w-[9rem] text-[11px] leading-tight text-destructive">
                                {cell.error}
                              </p>
                            )}
                          </td>
                        );
                      })}
                      <ResultCells result={s.result} muted={rowChanged} />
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
                    {columns.map((c, col) => {
                      const shown = shownCell(sheet, change, c.id, s.id);
                      return (
                        <td
                          key={c.id}
                          className={cn(
                            "border-b border-border px-3 py-1.5 tabular-nums",
                            (col === 0 || columns[col - 1].component !== c.component) && "border-l",
                          )}
                        >
                          {shown.value ? draftOf(shown.value).text : "—"}
                          {shown.queued && (
                            <span className="block text-[11px] font-medium text-amber-700 dark:text-amber-400">
                              not sent
                            </span>
                          )}
                        </td>
                      );
                    })}
                    <td colSpan={resultCols} className="border-b border-l border-border px-3 py-1.5" />
                  </tr>
                ))}
                {sheet.students.length === 0 && (
                  <tr>
                    <td colSpan={columns.length + resultCols + 1} className="px-3 py-6 text-center text-muted-foreground">
                      {sheet.is_elective
                        ? `No students take ${sheet.subject.name} in ${sheet.school_class.name}.`
                        : `There are no students in ${sheet.school_class.name} this term.`}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      {remarkFor && remarkCell && (
        <RemarkDialog
          key={remarkFor.key}
          label={remarkFor.label}
          remark={remarkCell.draft.remark}
          onClose={() => setRemarkFor(null)}
          onDone={(remark) => {
            setDraft(remarkFor.key, { remark });
            setRemarkFor(null);
          }}
        />
      )}
      <ConfirmDialog
        open={discardOpen}
        title="Discard changes"
        message={
          <>
            Discard the {plural(queuedCount, "score change")} for {sheet.school_class.name} ·{" "}
            {sheet.subject.name}{" "}saved on this device and not sent yet? They are deleted from this device and
            can&apos;t be brought back.
          </>
        }
        confirmLabel="Discard"
        pending={discarding}
        error={discardError}
        onConfirm={() => void discardQueued()}
        onCancel={() => setDiscardOpen(false)}
      />
      {dialog}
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

function CellInput({
  value,
  row,
  col,
  maxMarks,
  label,
  disabled,
  invalid,
  changed,
  canRemark,
  onChange,
  onRemark,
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
  canRemark: boolean;
  onChange: (text: string) => void;
  onRemark: () => void;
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
              title="Absent, exempt, clear or remark"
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
            <DropdownMenuItem disabled={!canRemark} onSelect={onRemark}>
              {canRemark ? "Remark…" : "Remark (enter a mark first)"}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}
