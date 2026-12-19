/** Words and numbers the Offline home shows. */

/** What the page reports after a download or a sync. */
export interface HomeReport {
  tone: "success" | "warning" | "error";
  text: string;
  details: string[];
}

import type { BundleName } from "@/lib/offline/device";
import type { OutboxSummary } from "@/lib/offline/outbox";
import { lessonTakeHref } from "@/components/offline/school/common";
import type { DownloadResult } from "@/lib/offline/sync";
import type { OfflineScope } from "@/lib/offline/types";

export const SCOPE_LABELS: Record<OfflineScope, string> = {
  mine: "My classes",
  all: "Whole school",
};

export const SCOPE_HINTS: Record<OfflineScope, string> = {
  mine: "Classes you are class teacher of or teach a subject in.",
  all: "Every class and student in the school. Takes longer and uses more space.",
};

export const BUNDLE_LABELS: Record<BundleName, string> = {
  school: "Classes and students",
  attendance: "Registers",
  exams: "Score sheets",
};

/** "1 class", "3 classes". */
export function plural(n: number, one: string, many: string): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

/** Stored size in KB below a megabyte, MB above. */
export function formatBytes(bytes: number): string {
  if (bytes <= 0) return "0 KB";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024)).toLocaleString("en-US")} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export const KIND_LABELS: Record<OutboxSummary["kind"], string> = {
  register: "Register",
  lesson: "Lesson register",
  scores: "Scores",
};

/** What a queued change is about: "Primary 3A · 14/01/2026",
 *  "Primary 3A · Mathematics, Period 2 · 14/01/2026" or
 *  "Mathematics · Primary 3A · Term 2". */
export function entryTitle(entry: OutboxSummary, formatDate: (iso: string) => string): string {
  if (entry.kind === "lesson") {
    const lesson = [entry.subject, entry.periodName].filter(Boolean).join(", ");
    return [entry.className, lesson || null, entry.date ? formatDate(entry.date) : null]
      .filter(Boolean)
      .join(" · ");
  }
  if (entry.kind === "register") {
    return [entry.className, entry.date ? formatDate(entry.date) : null].filter(Boolean).join(" · ");
  }
  return [entry.subject, entry.className, entry.termName].filter(Boolean).join(" · ");
}

/** Where a queued change is opened (and its conflicts settled). */
export function entryHref(entry: OutboxSummary): string | null {
  if (entry.kind === "lesson") {
    if (!entry.classId || !entry.date || !entry.periodId) return null;
    return lessonTakeHref(entry.classId, entry.periodId, entry.date);
  }
  if (entry.kind === "register") {
    if (!entry.classId || !entry.date) return null;
    return `/offline/registers/take?class=${encodeURIComponent(entry.classId)}&date=${encodeURIComponent(entry.date)}`;
  }
  if (!entry.classSubjectId || !entry.termId) return null;
  return `/offline/scores/sheet?cs=${encodeURIComponent(entry.classSubjectId)}&term=${encodeURIComponent(entry.termId)}`;
}

const SKIPPED_TEXT: Record<DownloadResult["skipped"][number], string> = {
  attendance: "Registers weren't downloaded: you don't have access to Attendance.",
  exams: "Score sheets weren't downloaded: you don't have access to Exams.",
};

/** The sentences reporting a finished download. */
export function downloadText(result: DownloadResult): { text: string; details: string[] } {
  return {
    text:
      `Downloaded ${plural(result.classes, "class", "classes")}, ` +
      `${plural(result.students, "student", "students")} and ` +
      `${plural(result.sheets, "score sheet", "score sheets")}.`,
    details: result.skipped.map((app) => SKIPPED_TEXT[app]),
  };
}
