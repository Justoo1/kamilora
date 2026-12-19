/**
 * Changes waiting to be sent: one entry per register (class and day), one
 * per lesson register (class, day and period) and one per score sheet (class subject and term). A later change to the same
 * register replaces its marks; a later change to the same score merges into
 * the sheet's entry. The entry keeps what the device started from (`base`),
 * which is what the server compares against when it is sent.
 */

import type { ScoreCell } from "@/lib/exams";
import { seal, unseal, type Sealed } from "./crypto";
import { idbAll, idbDelete, idbGet, idbPut } from "./db";
import { notifyOfflineChanged, requireKey, unlockedUserId } from "./session";
import type { CellChange, LessonChange, OfflineLine, RegisterChange, ScoresChange } from "./types";

export type OutboxKind = "register" | "lesson" | "scores";

/** What an entry holds, decrypted. */
export type OutboxChange = RegisterChange | LessonChange | ScoresChange;

/**
 * - pending: waiting to be sent.
 * - conflict: somebody else changed it first; the person picks.
 * - roster_changed: the class has new students to mark first.
 * - locked: the term's reports are published; scores can't be changed.
 * - refused: the server said no (the reason is in the entry).
 * - waiting_network: only from the school's network (office-only sign-in).
 */
export type OutboxState =
  | "pending"
  | "conflict"
  | "roster_changed"
  | "locked"
  | "refused"
  | "waiting_network";

export const OUTBOX_STATE_LABELS: Record<OutboxState, string> = {
  pending: "Waiting to sync",
  conflict: "Changed by someone else",
  roster_changed: "Class has changed",
  locked: "Scores locked",
  refused: "Not accepted",
  waiting_network: "Waiting for the school network",
};

/** States that need the person, not just a connection. */
export const NEEDS_ATTENTION: ReadonlySet<OutboxState> = new Set([
  "conflict",
  "roster_changed",
  "locked",
  "refused",
]);

/** What can be read without the PIN: enough to list and count. */
export interface OutboxSummary {
  id: string;
  kind: OutboxKind;
  state: OutboxState;
  userId: string;
  classId: string;
  className: string;
  /** Registers and lesson registers: the day. */
  date: string | null;
  /** Score sheets and lesson registers (no term). */
  classSubjectId: string | null;
  termId: string | null;
  subject: string | null;
  termName: string | null;
  /** Lesson registers: the period (absent on entries of other kinds kept
   *  before lesson registers). */
  periodId?: string | null;
  periodName?: string | null;
  createdAt: string;
  updatedAt: string;
  attempts: number;
}

interface OutboxRecord extends OutboxSummary {
  payload: Sealed;
}

export const registerEntryId = (classId: string, date: string) => `register:${classId}:${date}`;
/** The queue entry of a lesson's register taken on this device. */
export const lessonEntryId = (classId: string, date: string, periodId: string) =>
  `lesson:${classId}:${date}:${periodId}`;
export const scoresEntryId = (classSubjectId: string, termId: string) =>
  `scores:${classSubjectId}:${termId}`;
export const cellKey = (assessmentId: string, studentId: string) => `${assessmentId}:${studentId}`;

function summaryOf(record: OutboxRecord): OutboxSummary {
  const { payload: _payload, ...summary } = record;
  void _payload;
  return summary;
}

export async function listOutbox(): Promise<OutboxSummary[]> {
  const records = await idbAll<OutboxRecord>("outbox");
  return records
    .map(summaryOf)
    .sort((a, b) => a.createdAt.localeCompare(b.createdAt) || a.id.localeCompare(b.id));
}

export async function readEntry<T extends OutboxChange>(
  id: string,
): Promise<{ summary: OutboxSummary; change: T } | null> {
  const record = await idbGet<OutboxRecord>("outbox", id);
  if (!record) return null;
  return { summary: summaryOf(record), change: await unseal<T>(requireKey(), record.payload) };
}

async function write(
  summary: OutboxSummary,
  change: OutboxChange,
): Promise<OutboxSummary> {
  const record: OutboxRecord = { ...summary, payload: await seal(requireKey(), change) };
  await idbPut("outbox", record);
  notifyOfflineChanged();
  return summary;
}

export async function discardEntry(id: string): Promise<void> {
  await idbDelete("outbox", id);
  notifyOfflineChanged();
}

function owner(): string {
  const userId = unlockedUserId();
  if (!userId) throw new Error("Unlock this device first.");
  return userId;
}

// ── Registers ─────────────────────────────────────────────────────────────────

export interface RegisterInput {
  classId: string;
  className: string;
  date: string;
  lines: OfflineLine[];
  notes: string | null;
  /** The register this device knew when it was opened. */
  baseExists: boolean;
  baseUpdatedAt: string | null;
}

/** Keep a register taken or corrected on this device. An existing entry for
 *  the same class and day keeps its base and the time it was first taken. */
export async function saveRegister(input: RegisterInput, now = new Date()): Promise<OutboxSummary> {
  const id = registerEntryId(input.classId, input.date);
  const existing = await readEntry<RegisterChange>(id);
  const stamp = now.toISOString();
  const change: RegisterChange = {
    classId: input.classId,
    className: input.className,
    date: input.date,
    lines: input.lines,
    notes: input.notes,
    baseExists: existing ? existing.change.baseExists : input.baseExists,
    baseUpdatedAt: existing ? existing.change.baseUpdatedAt : input.baseUpdatedAt,
    recordedAt: existing ? existing.change.recordedAt : stamp,
  };
  return write(
    {
      id,
      kind: "register",
      state: "pending",
      userId: existing?.summary.userId ?? owner(),
      classId: input.classId,
      className: input.className,
      date: input.date,
      classSubjectId: null,
      termId: null,
      subject: null,
      termName: null,
      createdAt: existing?.summary.createdAt ?? stamp,
      updatedAt: stamp,
      attempts: 0,
    },
    change,
  );
}

// ── Lesson registers ──────────────────────────────────────────────────────────

export interface LessonInput extends RegisterInput {
  periodId: string;
  periodName: string;
  classSubjectId: string;
  subject: string;
}

/** Keep a lesson's register taken or corrected on this device, as
 *  `saveRegister` does a day's. */
export async function saveLessonRegister(input: LessonInput, now = new Date()): Promise<OutboxSummary> {
  const id = lessonEntryId(input.classId, input.date, input.periodId);
  const existing = await readEntry<LessonChange>(id);
  const stamp = now.toISOString();
  const change: LessonChange = {
    classId: input.classId,
    className: input.className,
    date: input.date,
    periodId: input.periodId,
    periodName: input.periodName,
    classSubjectId: input.classSubjectId,
    subject: input.subject,
    lines: input.lines,
    notes: input.notes,
    baseExists: existing ? existing.change.baseExists : input.baseExists,
    baseUpdatedAt: existing ? existing.change.baseUpdatedAt : input.baseUpdatedAt,
    recordedAt: existing ? existing.change.recordedAt : stamp,
  };
  return write(
    {
      id,
      kind: "lesson",
      state: "pending",
      userId: existing?.summary.userId ?? owner(),
      classId: input.classId,
      className: input.className,
      date: input.date,
      classSubjectId: input.classSubjectId,
      termId: null,
      subject: input.subject,
      termName: null,
      periodId: input.periodId,
      periodName: input.periodName,
      createdAt: existing?.summary.createdAt ?? stamp,
      updatedAt: stamp,
      attempts: 0,
    },
    change,
  );
}

/**
 * Settle a register or lesson register the server sent back (changed by
 * someone else, or the class changed): the person's chosen marks, sent
 * against the server's copy.
 */
export async function resolveRegister(
  id: string,
  lines: OfflineLine[],
  notes: string | null,
  now = new Date(),
): Promise<OutboxSummary> {
  const entry = await readEntry<RegisterChange | LessonChange>(id);
  if (!entry) throw new Error("This change is no longer on the device.");
  const server = entry.change.server;
  const change: RegisterChange | LessonChange = {
    ...entry.change,
    lines,
    notes,
    baseExists: server ? server.exists : entry.change.baseExists,
    baseUpdatedAt: server ? server.updated_at : entry.change.baseUpdatedAt,
    server: undefined,
    missing: undefined,
    problem: undefined,
  };
  return write(
    { ...entry.summary, state: "pending", updatedAt: now.toISOString(), attempts: 0 },
    change,
  );
}

// ── Score sheets ──────────────────────────────────────────────────────────────

export interface SheetRef {
  classSubjectId: string;
  termId: string;
  classId: string;
  className: string;
  subject: string;
  termName: string;
}

export function sameCell(
  a: { status: CellChange["status"]; score: number | null; remark: string | null } | null,
  b: ScoreCell | null,
): boolean {
  const left = a && a.status !== null ? a : null;
  if (!left || !b) return !left && !b;
  return (
    left.status === b.status &&
    (left.status === "scored" ? left.score === b.score : true) &&
    (left.remark || null) === (b.remark || null)
  );
}

/** Keep score changes for one sheet. A cell set back to what the device
 *  started from leaves the entry; an entry with no cells left is removed. */
export async function saveScoreCells(
  sheet: SheetRef,
  cells: Omit<CellChange, "base">[],
  baseOf: (assessmentId: string, studentId: string) => ScoreCell | null,
  now = new Date(),
): Promise<OutboxSummary | null> {
  const id = scoresEntryId(sheet.classSubjectId, sheet.termId);
  const existing = await readEntry<ScoresChange>(id);
  const stamp = now.toISOString();
  const merged: Record<string, CellChange> = { ...(existing?.change.cells ?? {}) };
  for (const cell of cells) {
    const key = cellKey(cell.assessment_id, cell.student_id);
    const base = merged[key]?.base ?? baseOf(cell.assessment_id, cell.student_id);
    const next: CellChange = {
      ...cell,
      score: cell.status === "scored" ? cell.score : null,
      remark: cell.status === null ? null : cell.remark || null,
      base,
    };
    if (sameCell(next, base)) delete merged[key];
    else merged[key] = next;
  }
  if (!Object.keys(merged).length) {
    if (existing) await discardEntry(id);
    return null;
  }
  // An edit is a fresh try after a refusal (the person has changed what was
  // refused); a conflict still needs its picks, a locked sheet is still
  // locked and a sheet waiting for the office network still waits.
  const prior = existing?.summary.state;
  const state: OutboxState = prior && prior !== "refused" ? prior : "pending";
  const change: ScoresChange = {
    classSubjectId: sheet.classSubjectId,
    termId: sheet.termId,
    subject: sheet.subject,
    className: sheet.className,
    termName: sheet.termName,
    cells: merged,
    recordedAt: existing?.change.recordedAt ?? stamp,
    conflicts: existing?.change.conflicts,
    problem: state === "pending" ? undefined : existing?.change.problem,
  };
  return write(
    {
      id,
      kind: "scores",
      state,
      userId: existing?.summary.userId ?? owner(),
      classId: sheet.classId,
      className: sheet.className,
      date: null,
      classSubjectId: sheet.classSubjectId,
      termId: sheet.termId,
      subject: sheet.subject,
      termName: sheet.termName,
      createdAt: existing?.summary.createdAt ?? stamp,
      updatedAt: stamp,
      attempts: 0,
    },
    change,
  );
}

/**
 * Settle the cells somebody else changed first: "mine" sends the device's
 * value against what is stored now; "theirs" drops the device's change.
 */
export async function resolveScores(
  id: string,
  picks: Record<string, "mine" | "theirs">,
  now = new Date(),
): Promise<OutboxSummary | null> {
  const entry = await readEntry<ScoresChange>(id);
  if (!entry) throw new Error("This change is no longer on the device.");
  const cells = { ...entry.change.cells };
  const left: NonNullable<ScoresChange["conflicts"]> = [];
  for (const conflict of entry.change.conflicts ?? []) {
    const key = cellKey(conflict.assessment_id, conflict.student_id);
    const pick = picks[key];
    if (pick === "theirs") delete cells[key];
    else if (pick === "mine" && cells[key]) cells[key] = { ...cells[key], base: conflict.theirs };
    else left.push(conflict);
  }
  if (!Object.keys(cells).length) {
    await discardEntry(id);
    return null;
  }
  return write(
    {
      ...entry.summary,
      state: left.length ? "conflict" : "pending",
      updatedAt: now.toISOString(),
      attempts: 0,
    },
    { ...entry.change, cells, conflicts: left.length ? left : undefined, problem: undefined },
  );
}

/** Record what happened when an entry was sent (sync.ts). */
export async function markEntry(
  id: string,
  state: OutboxState,
  patch: Partial<RegisterChange> | Partial<LessonChange> | Partial<ScoresChange>,
  now = new Date(),
): Promise<void> {
  const entry = await readEntry<OutboxChange>(id);
  if (!entry) return;
  await write(
    {
      ...entry.summary,
      state,
      updatedAt: now.toISOString(),
      attempts: entry.summary.attempts + 1,
    },
    { ...entry.change, ...patch } as OutboxChange,
  );
}

/** Replace an entry's change outright (a score sheet with fewer cells left). */
export async function replaceChange(
  id: string,
  state: OutboxState,
  change: OutboxChange,
  now = new Date(),
): Promise<void> {
  const record = await idbGet<OutboxRecord>("outbox", id);
  if (!record) return;
  await write(
    { ...summaryOf(record), state, updatedAt: now.toISOString(), attempts: record.attempts + 1 },
    change,
  );
}
