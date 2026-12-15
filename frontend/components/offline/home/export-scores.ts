/**
 * A score sheet the server refused because its term's reports are published
 * (scores locked), written to an .xlsx in the browser so the teacher keeps a
 * copy of what they entered before discarding it. Names come from the
 * downloaded score sheet; an id stands in for one that isn't there.
 */

import * as XLSX from "xlsx";
import { SCORE_STATUS_LABELS, type Sheet as ScoreSheet } from "@/lib/exams";
import type { ScoresChange } from "@/lib/offline/types";

export const EXPORT_HEADER = ["Student", "Student number", "Assessment", "Status", "Score", "Remark"];

export function lockedScoreRows(change: ScoresChange, sheet: ScoreSheet | null): (string | number)[][] {
  const students = new Map((sheet?.students ?? []).map((s) => [s.id, s]));
  const assessments = new Map((sheet?.assessments ?? []).map((a) => [a.id, a]));
  const order = new Map((sheet?.assessments ?? []).map((a, i) => [a.id, i]));
  const rows = Object.values(change.cells).map((cell) => {
    const student = students.get(cell.student_id);
    return {
      student: student?.full_name ?? cell.student_id,
      number: student?.student_number ?? "",
      assessmentAt: order.get(cell.assessment_id) ?? Number.MAX_SAFE_INTEGER,
      assessment: assessments.get(cell.assessment_id)?.name ?? cell.assessment_id,
      status: cell.status ? SCORE_STATUS_LABELS[cell.status] : "Cleared",
      score: cell.status === "scored" && cell.score !== null ? cell.score : "",
      remark: cell.remark ?? "",
    };
  });
  rows.sort(
    (a, b) =>
      a.student.localeCompare(b.student, undefined, { sensitivity: "base", numeric: true }) ||
      a.assessmentAt - b.assessmentAt ||
      a.assessment.localeCompare(b.assessment),
  );
  return rows.map((r) => [r.student, r.number, r.assessment, r.status, r.score, r.remark]);
}

function slug(text: string): string {
  return (
    text
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "sheet"
  );
}

export function lockedScoresFileName(change: ScoresChange): string {
  return `unsent-scores-${slug(change.subject)}-${slug(change.className)}-${slug(change.termName)}.xlsx`;
}

/** Build and download the file. */
export function exportLockedScores(change: ScoresChange, sheet: ScoreSheet | null): void {
  const ws = XLSX.utils.aoa_to_sheet([EXPORT_HEADER, ...lockedScoreRows(change, sheet)]);
  ws["!cols"] = [{ wch: 28 }, { wch: 14 }, { wch: 24 }, { wch: 10 }, { wch: 8 }, { wch: 40 }];
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Unsent scores");
  XLSX.writeFile(wb, lockedScoresFileName(change));
}
