/**
 * Talking to the server: downloading the bundles, and sending the queue.
 *
 * Sending stops at the first sign that the connection or the session is
 * gone (nothing is lost: the entry stays queued). An entry the server sends
 * back (changed by someone else, class changed, scores locked, refused) is
 * kept with the reason and the server's copy, for the person to settle on
 * the Offline page.
 */

import { ApiError, apiClient } from "@/lib/api-client";
import type { LessonSheet, Sheet as RegisterSheet } from "@/lib/attendance";
import type { Sheet as ScoreSheet } from "@/lib/exams";
import { PAGES_CACHE, readProfile, updateProfile, wipeDownloads, type BundleName } from "./device";
import {
  discardEntry,
  listOutbox,
  markEntry,
  readEntry,
  replaceChange,
  type OutboxSummary,
} from "./outbox";
import { unlockedUserId } from "./session";
import { appendLog, readBundle, saveBundle } from "./store";
import type {
  AttendanceBundle,
  ExamsBundle,
  LessonChange,
  OfflineLessonRegister,
  OfflineScope,
  RegisterChange,
  SchoolBundle,
  ScoreConflict,
  ScoresChange,
  SyncLogEntry,
} from "./types";

/** The pages that work with no connection (the service worker keeps them). */
export const OFFLINE_PAGES = [
  "/offline",
  "/offline/registers",
  "/offline/registers/take",
  "/offline/registers/lesson",
  "/offline/scores",
  "/offline/scores/sheet",
  "/offline/students",
  "/offline/students/view",
  "/offline/classes/view",
];

export interface OfflineSettings {
  offline_allowed: boolean;
  offline_max_days: number;
}

export const getOfflineSettings = () =>
  apiClient.get<OfflineSettings>("/company/offline-settings");
export const setOfflineSettings = (body: OfflineSettings) =>
  apiClient.put<OfflineSettings>("/company/offline-settings", body);

/** No connection, or the server couldn't be reached: try again later. */
export function isConnectionError(err: unknown): boolean {
  if (err instanceof ApiError) {
    return err.status === 0 || err.code === "offline" || err.code === "refresh_unavailable" || err.status >= 502;
  }
  return err instanceof TypeError;
}

function details(err: ApiError): Record<string, unknown> {
  return err.details && typeof err.details === "object" ? (err.details as Record<string, unknown>) : {};
}

// ── Download ──────────────────────────────────────────────────────────────────

export interface DownloadResult {
  /** Apps whose part could not be downloaded (no access): their pages stay empty. */
  skipped: ("attendance" | "exams")[];
  classes: number;
  students: number;
  sheets: number;
}

async function optional<T>(path: string): Promise<T | null> {
  try {
    return await apiClient.get<T>(path);
  } catch (err) {
    if (err instanceof ApiError && (err.status === 403 || err.status === 404)) return null;
    throw err;
  }
}

/** Download the School data, registers and score sheets for `scope`. */
export async function downloadBundles(scope: OfflineScope, now = new Date()): Promise<DownloadResult> {
  const profile = await readProfile();
  if (!profile || unlockedUserId() !== profile.userId) {
    throw new Error("Unlock this device first.");
  }
  const settings = await getOfflineSettings();
  if (!settings.offline_allowed) {
    await wipeDownloads();
    throw new Error("Your organisation has turned off working offline.");
  }
  const q = `?scope=${scope}`;
  const school = await apiClient.get<SchoolBundle>(`/school/offline/bundle${q}`);
  const attendance = await optional<AttendanceBundle>(`/attendance/offline/bundle${q}`);
  const exams = await optional<ExamsBundle>(`/exams/offline/bundle${q}`);

  const sizes: Partial<Record<BundleName, number>> = {};
  sizes.school = await saveBundle("school", school);
  if (attendance) sizes.attendance = await saveBundle("attendance", attendance);
  if (exams) sizes.exams = await saveBundle("exams", exams);
  const stamp = now.toISOString();
  await updateProfile({
    scope,
    maxDays: settings.offline_max_days,
    sizes,
    downloadedAt: stamp,
    lastSyncAt: stamp,
  });
  void cacheOfflinePages();
  const skipped: DownloadResult["skipped"] = [];
  if (!attendance) skipped.push("attendance");
  if (!exams) skipped.push("exams");
  return {
    skipped,
    classes: school.classes.length,
    students: school.students.length,
    sheets: exams?.sheets.length ?? 0,
  };
}

/** Ask the service worker to keep the offline pages and their files. */
export async function cacheOfflinePages(): Promise<void> {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;
  try {
    const registration = await navigator.serviceWorker.ready;
    registration.active?.postMessage({ type: "cache-pages", urls: OFFLINE_PAGES, cache: PAGES_CACHE });
  } catch {
    /* No service worker: the pages work only while this tab stays open. */
  }
}

// ── Sending the queue ─────────────────────────────────────────────────────────

export interface SyncReport {
  sent: number;
  /** Entries the server sent back for the person to settle. */
  needAttention: number;
  /** Why sending stopped early, if it did. */
  stopped: "offline" | "signed_out" | "locked" | "other_user" | null;
}

function registerSent(change: RegisterChange, sheet: RegisterSheet, dropped: string[]): SyncLogEntry {
  return {
    at: new Date().toISOString(),
    kind: "register",
    title: change.className,
    date: change.date,
    text: change.baseExists ? "Register correction sent." : "Register sent.",
    details: [
      ...(dropped.length ? [`Left out (no longer in ${change.className}): ${dropped.join(", ")}.`] : []),
      ...(sheet.notices_sent ? [`Absence emails sent to ${sheet.notices_sent} guardian address(es).`] : []),
    ],
  };
}

/** Keep the server's copy of a register in the device's Attendance download:
 *  after a register is sent, and after the person picks "Use theirs". */
export async function keepRegister(sheet: RegisterSheet): Promise<void> {
  const bundle = await readBundle("attendance");
  if (!bundle) return;
  const others = bundle.registers.filter((r) => !(r.class_id === sheet.class_id && r.date === sheet.date));
  if (!sheet.exists || !sheet.id) {
    // None on the server (deleted, or never taken): drop the device's copy.
    if (others.length !== bundle.registers.length) {
      bundle.registers = others;
      await saveBundle("attendance", bundle);
    }
    return;
  }
  const register = {
    id: sheet.id,
    class_id: sheet.class_id,
    date: sheet.date,
    updated_at: sheet.updated_at,
    notes: sheet.notes,
    taken_by: sheet.taken_by?.name ?? null,
    taken_at: sheet.taken_at,
    lines: sheet.lines
      .filter((l) => l.in_class && l.recorded)
      .map((l) => ({
        student_id: l.student_id,
        status: l.status,
        minutes_late: l.minutes_late,
        reason: l.reason,
      })),
  };
  bundle.registers = [...others, register];
  await saveBundle("attendance", bundle);
}

function lessonSent(change: LessonChange, sheet: LessonSheet, dropped: string[]): SyncLogEntry {
  const who = change.subject ? `${change.className} · ${change.subject}` : change.className;
  return {
    at: new Date().toISOString(),
    kind: "lesson",
    title: `${who}, ${change.periodName}`,
    date: change.date,
    text: change.baseExists ? "Lesson register correction sent." : "Lesson register sent.",
    details: [
      ...(dropped.length ? [`Left out (no longer on this lesson's register): ${dropped.join(", ")}.`] : []),
      ...(sheet.notices_sent ? [`Emails sent to ${sheet.notices_sent} guardian address(es).`] : []),
    ],
  };
}

/** Keep the server's copy of a lesson register in the device's Attendance
 *  download, as `keepRegister` does a day's. */
export async function keepLessonRegister(sheet: LessonSheet): Promise<void> {
  if (!sheet.exists || !sheet.id) return;
  const bundle = await readBundle("attendance");
  if (!bundle) return;
  const register: OfflineLessonRegister = {
    id: sheet.id,
    class_id: sheet.class_id,
    date: sheet.date,
    period_id: sheet.period.id,
    class_subject_id: sheet.class_subject_id,
    subject: sheet.subject,
    teacher_id: sheet.teacher?.id ?? null,
    teacher: sheet.teacher?.name ?? null,
    is_elective: sheet.is_elective,
    updated_at: sheet.updated_at,
    notes: sheet.notes,
    taken_by: sheet.taken_by?.name ?? null,
    taken_at: sheet.taken_at,
    lines: sheet.lines
      .filter((l) => l.in_class && l.recorded)
      .map((l) => ({
        student_id: l.student_id,
        status: l.status,
        minutes_late: l.minutes_late,
        reason: l.reason,
      })),
  };
  bundle.lesson_registers = [
    ...(bundle.lesson_registers ?? []).filter(
      (r) => !(r.class_id === sheet.class_id && r.date === sheet.date && r.period_id === sheet.period.id),
    ),
    register,
  ];
  await saveBundle("attendance", bundle);
}

async function keepSheet(sheet: ScoreSheet): Promise<void> {
  const bundle = await readBundle("exams");
  if (!bundle) return;
  const index = bundle.sheets.findIndex(
    (s) => s.class_subject_id === sheet.class_subject_id && s.term.id === sheet.term.id,
  );
  const { saved: _s, conflicts: _c, dropped: _d, ...plain } = sheet as ScoreSheet & {
    saved?: number;
    conflicts?: unknown;
    dropped?: unknown;
  };
  void _s;
  void _c;
  void _d;
  if (index >= 0) bundle.sheets[index] = plain;
  else bundle.sheets.push(plain);
  await saveBundle("exams", bundle);
}

type Outcome = "sent" | "attention" | "waiting" | "offline" | "signed_out";

function classifyCommon(err: unknown): Outcome | null {
  if (isConnectionError(err)) return "offline";
  if (err instanceof ApiError && err.status === 401) return "signed_out";
  return null;
}

/** What the server sends back for a register, and when it can't be saved. */
async function settleRefusal(entry: OutboxSummary, err: unknown): Promise<Outcome> {
  const common = classifyCommon(err);
  if (common) return common;
  if (!(err instanceof ApiError)) throw err;
  const info = details(err);
  if (err.status === 409 && err.code === "register_changed") {
    await markEntry(entry.id, "conflict", { server: info.sheet as RegisterSheet, problem: err.message });
  } else if (err.status === 409 && err.code === "roster_changed") {
    await markEntry(entry.id, "roster_changed", {
      server: info.sheet as RegisterSheet,
      missing: info.missing as RegisterChange["missing"],
      dropped: info.dropped as string[],
      problem: err.message,
    });
  } else if (err.status === 403 && err.code === "office_network_only") {
    await markEntry(entry.id, "waiting_network", { problem: err.message });
  } else {
    await markEntry(entry.id, "refused", { problem: err.message });
  }
  return err.code === "office_network_only" ? "waiting" : "attention";
}

function sheetBody(change: RegisterChange | LessonChange) {
  return {
    lines: change.lines,
    notes: change.notes,
    base_exists: change.baseExists,
    base_updated_at: change.baseUpdatedAt,
    recorded_at: change.recordedAt,
  };
}

async function sendRegister(entry: OutboxSummary, log: SyncLogEntry[]): Promise<Outcome> {
  const read = await readEntry<RegisterChange>(entry.id);
  if (!read) return "sent";
  const change = read.change;
  const path = `/attendance/sheet?class_id=${encodeURIComponent(change.classId)}&date=${change.date}`;
  try {
    const sheet = await apiClient.put<RegisterSheet & { dropped?: string[] }>(path, sheetBody(change));
    await discardEntry(entry.id);
    await keepRegister(sheet);
    log.push(registerSent(change, sheet, sheet.dropped ?? []));
    return "sent";
  } catch (err) {
    return settleRefusal(entry, err);
  }
}

/** In "by lesson" mode the server works the day's register out from its
 *  lessons whenever one is saved: fetch it so the device's copy matches.
 *  Best effort: the lesson is already sent, and the next download catches up. */
async function refreshDayRegister(classId: string, date: string): Promise<void> {
  try {
    const sheet = await apiClient.get<RegisterSheet>(
      `/attendance/sheet?class_id=${encodeURIComponent(classId)}&date=${date}`,
    );
    await keepRegister(sheet);
  } catch {
    // Left as downloaded until the next download.
  }
}

/** A lesson's register: the same body, answers and conflicts as a day's
 *  (`PUT /attendance/lesson-sheet`). */
async function sendLesson(entry: OutboxSummary, log: SyncLogEntry[]): Promise<Outcome> {
  const read = await readEntry<LessonChange>(entry.id);
  if (!read) return "sent";
  const change = read.change;
  const path =
    `/attendance/lesson-sheet?class_id=${encodeURIComponent(change.classId)}` +
    `&period_id=${encodeURIComponent(change.periodId)}&date=${change.date}`;
  try {
    const sheet = await apiClient.put<LessonSheet>(path, sheetBody(change));
    await discardEntry(entry.id);
    await keepLessonRegister(sheet);
    if (sheet.mode === "lesson") await refreshDayRegister(change.classId, change.date);
    log.push(lessonSent(change, sheet, sheet.dropped ?? []));
    return "sent";
  } catch (err) {
    return settleRefusal(entry, err);
  }
}

async function sendScores(entry: OutboxSummary, log: SyncLogEntry[]): Promise<Outcome> {
  const read = await readEntry<ScoresChange>(entry.id);
  if (!read) return "sent";
  const change = read.change;
  const path =
    `/exams/sheet?class_subject_id=${encodeURIComponent(change.classSubjectId)}` +
    `&term_id=${encodeURIComponent(change.termId)}`;
  try {
    const sheet = await apiClient.put<
      ScoreSheet & { saved: number; conflicts: ScoreConflict[]; dropped: string[] }
    >(path, {
      check_base: true,
      recorded_at: change.recordedAt,
      scores: Object.values(change.cells).map((c) => ({
        assessment_id: c.assessment_id,
        student_id: c.student_id,
        status: c.status,
        score: c.status === "scored" ? c.score : null,
        remark: c.remark,
        base: c.base,
      })),
    });
    await keepSheet(sheet);
    const conflicts = sheet.conflicts ?? [];
    const title = `${change.subject} · ${change.className}`;
    log.push({
      at: new Date().toISOString(),
      kind: "scores",
      title,
      text: `${sheet.saved} score(s) sent for ${change.termName}.`,
      details: [
        ...(sheet.dropped ?? []).map((d) => `Left out: ${d}.`),
        ...(conflicts.length ? [`${conflicts.length} score(s) were changed by someone else first.`] : []),
      ],
    });
    if (!conflicts.length) {
      await discardEntry(entry.id);
      return "sent";
    }
    const keep = new Set(conflicts.map((c) => `${c.assessment_id}:${c.student_id}`));
    const cells = Object.fromEntries(Object.entries(change.cells).filter(([k]) => keep.has(k)));
    await replaceChange(entry.id, "conflict", { ...change, cells, conflicts, problem: undefined });
    return "attention";
  } catch (err) {
    const common = classifyCommon(err);
    if (common) return common;
    if (!(err instanceof ApiError)) throw err;
    if (err.status === 409 && err.code === "scores_locked") {
      await markEntry(entry.id, "locked", { problem: err.message });
    } else if (err.status === 403 && err.code === "office_network_only") {
      await markEntry(entry.id, "waiting_network", { problem: err.message });
      return "waiting";
    } else {
      await markEntry(entry.id, "refused", { problem: err.message });
    }
    return "attention";
  }
}

let running: Promise<SyncReport> | null = null;

/**
 * Send everything waiting, oldest first. One run at a time per tab; only
 * the person the queue belongs to sends it (`signedInUserId`).
 */
export function syncOutbox(signedInUserId: string): Promise<SyncReport> {
  if (running) return running;
  running = (async (): Promise<SyncReport> => {
    const report: SyncReport = { sent: 0, needAttention: 0, stopped: null };
    const profile = await readProfile();
    if (!profile) return report;
    if (profile.userId !== signedInUserId) return { ...report, stopped: "other_user" };
    if (unlockedUserId() !== profile.userId) return { ...report, stopped: "locked" };
    const log: SyncLogEntry[] = [];
    try {
      for (const entry of await listOutbox()) {
        if (entry.state !== "pending" && entry.state !== "waiting_network") continue;
        if (entry.userId !== signedInUserId) continue;
        const outcome =
          entry.kind === "register"
            ? await sendRegister(entry, log)
            : entry.kind === "lesson"
              ? await sendLesson(entry, log)
              : await sendScores(entry, log);
        if (outcome === "offline" || outcome === "signed_out") {
          report.stopped = outcome;
          break;
        }
        if (outcome === "sent") report.sent += 1;
        else if (outcome === "attention") report.needAttention += 1;
      }
      if (report.sent || report.needAttention) {
        await updateProfile({ lastSyncAt: new Date().toISOString() });
      }
    } finally {
      await appendLog(log);
    }
    return report;
  })().finally(() => {
    running = null;
  });
  return running;
}

/** A human line for a sync report, or null when there is nothing to say. */
export function reportText(report: SyncReport): string | null {
  const parts: string[] = [];
  if (report.sent) parts.push(`${report.sent} change(s) sent.`);
  if (report.needAttention) parts.push(`${report.needAttention} need your attention on the Offline page.`);
  if (report.stopped === "offline") parts.push("The connection dropped; the rest will be sent later.");
  if (report.stopped === "signed_out") parts.push("Sign in again to send the rest.");
  return parts.length ? parts.join(" ") : null;
}
