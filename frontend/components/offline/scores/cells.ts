/**
 * The offline score sheet's cell rules, shared by the grid and the conflict
 * list. A cell is read exactly as the online sheet reads it (`parseCell`:
 * a mark with at most 2 decimals, 0 to the assessment's maximum, ABS, EX or
 * blank); the remark is kept as typed (trimmed, at most 255 characters) and
 * goes with a cleared cell.
 */

import { cellText, parseCell } from "@/components/exams/ScoreSheetContent";
import { EXM_LIMITS, SCORE_STATUS_LABELS, formatMark, type ScoreCell, type Sheet } from "@/lib/exams";
import { cellKey } from "@/lib/offline/outbox";
import type { CellChange, ScoresChange } from "@/lib/offline/types";

/** What a cell holds: null = not entered. */
export type CellValue = ScoreCell | null;

/** What the person typed in a cell, before it is read. */
export interface CellDraft {
  text: string;
  remark: string;
}

export interface ReadCell {
  value: CellValue;
  /** The mark's problem (shown under the cell). */
  error?: string;
}

/** The cell as the downloaded sheet has it (the base a change is sent against). */
export function downloadedCell(sheet: Sheet, assessmentId: string, studentId: string): CellValue {
  const student = sheet.students.find((s) => s.id === studentId);
  return student?.scores[assessmentId] ?? null;
}

/** A queued change as a cell value (a cleared cell is null). */
export function changeValue(change: CellChange): CellValue {
  if (change.status === null) return null;
  return {
    status: change.status,
    score: change.status === "scored" ? change.score : null,
    remark: change.remark || null,
  };
}

/** What the page shows: the queued change if there is one, else the downloaded cell. */
export function shownCell(
  sheet: Sheet,
  queued: ScoresChange | null | undefined,
  assessmentId: string,
  studentId: string,
): { value: CellValue; queued: boolean } {
  const change = queued?.cells[cellKey(assessmentId, studentId)];
  if (change) return { value: changeValue(change), queued: true };
  return { value: downloadedCell(sheet, assessmentId, studentId), queued: false };
}

export function draftOf(value: CellValue): CellDraft {
  return { text: value ? cellText(value) : "", remark: value?.remark ?? "" };
}

/** Read a draft against the assessment's maximum. Never rounds or drops. */
export function readDraft(draft: CellDraft, maxMarks: number): ReadCell {
  const parsed = parseCell(draft.text, maxMarks);
  if (parsed.error) return { value: null, error: parsed.error };
  if (parsed.status === null) return { value: null };
  const remark = draft.remark.trim();
  if (remark.length > EXM_LIMITS.remark)
    return {
      value: null,
      error: `Remark must be ${EXM_LIMITS.remark} characters or fewer.`,
    };
  return {
    value: { status: parsed.status, score: parsed.score, remark: remark || null },
  };
}

/** Two cell values are the same score (status, mark when scored, remark). */
export function sameValue(a: CellValue, b: CellValue): boolean {
  if (!a || !b) return !a && !b;
  return (
    a.status === b.status &&
    (a.status === "scored" ? a.score === b.score : true) &&
    (a.remark || null) === (b.remark || null)
  );
}

/** "14.5", "ABS", "EX" or "Not entered", with the remark after it. */
export function describeCell(value: CellValue): string {
  if (!value) return "Not entered";
  const mark =
    value.status === "scored"
      ? formatMark(value.score)
      : `${cellText(value)} (${SCORE_STATUS_LABELS[value.status].toLowerCase()})`;
  return value.remark ? `${mark} · “${value.remark}”` : mark;
}
