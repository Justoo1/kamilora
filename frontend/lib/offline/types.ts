/** What the three bundle routes send (backend `services/offline.py` of school, attendance and exams). */

import type {
  AttendanceMode,
  AttendanceStatus,
  LessonSheet,
  Sheet as RegisterSheet,
} from "@/lib/attendance";
import type { ScoreCell, ScoreStatus, Sheet as ScoreSheet } from "@/lib/exams";

export type OfflineScope = "mine" | "all";

export interface OfflineTerm {
  id: string;
  name: string;
  start_date: string;
  end_date: string;
}

export interface OfflineClosure {
  name: string;
  start_date: string;
  end_date: string;
}

export interface OfflinePeriod {
  id: string;
  name: string;
  sequence: number;
  start_time: string;
  end_time: string;
  is_break: boolean;
}

export interface OfflineClass {
  id: string;
  name: string;
  grade_level: string | null;
  class_teacher: string | null;
  room: string | null;
  mine: boolean;
}

export interface OfflineEnrollment {
  class_id: string;
  student_id: string;
  enrolled_on: string;
  ended_on: string | null;
}

export interface OfflineGuardian {
  name: string;
  relationship: string;
  is_primary: boolean;
  is_emergency_contact: boolean;
  phone: string | null;
  mobile: string | null;
  email: string | null;
}

export interface OfflineStudent {
  id: string;
  student_number: string;
  first_name: string;
  last_name: string;
  full_name: string;
  gender: string | null;
  date_of_birth: string | null;
  status: string;
  phone: string | null;
  email: string | null;
  address: string | null;
  medical_notes: string | null;
  /** The 200 px thumbnail as a data URI; absent in bundles saved before it. */
  photo?: string | null;
  guardians: OfflineGuardian[];
}

export interface OfflineLesson {
  class_id: string;
  term_id: string;
  weekday: number;
  period_id: string;
  subject: string;
  teacher: string | null;
  room: string | null;
  /** For lesson registers (absent in bundles saved before them): the class
   *  subject, the lesson's teacher (the slot's, else the class subject's)
   *  and whether only the students who take it are on its register. */
  class_subject_id?: string | null;
  teacher_id?: string | null;
  /** The name of `teacher_id`'s teacher (`teacher` is the slot's own only). */
  teacher_name?: string | null;
  is_elective?: boolean;
}

/** A student taking an elective class subject. */
export interface OfflineElective {
  class_subject_id: string;
  student_id: string;
}

export interface SchoolBundle {
  generated_at: string;
  today: string;
  time_zone: string;
  scope: OfflineScope;
  year: { id: string; name: string; start_date: string; end_date: string } | null;
  terms: OfflineTerm[];
  school_days: number[];
  closures: OfflineClosure[];
  periods: OfflinePeriod[];
  classes: OfflineClass[];
  enrollments: OfflineEnrollment[];
  students: OfflineStudent[];
  timetable: OfflineLesson[];
  /** Absent in bundles saved before lesson registers: none known. */
  electives?: OfflineElective[];
}

export interface OfflineLine {
  student_id: string;
  status: AttendanceStatus;
  minutes_late: number | null;
  reason: string | null;
}

export interface OfflineRegister {
  id: string;
  class_id: string;
  date: string;
  updated_at: string | null;
  notes: string | null;
  taken_by: string | null;
  taken_at: string | null;
  lines: OfflineLine[];
}

export interface OfflineLessonRegister {
  id: string;
  class_id: string;
  date: string;
  period_id: string;
  class_subject_id: string;
  subject: string;
  teacher_id: string | null;
  /** The register's teacher's name (absent in bundles saved before it). */
  teacher?: string | null;
  /** Only the students who take the subject are on it (absent in bundles
   *  saved before it: then worked out from the timetable). */
  is_elective?: boolean;
  updated_at: string | null;
  notes: string | null;
  taken_by: string | null;
  taken_at: string | null;
  lines: OfflineLine[];
}

export interface AttendanceBundle {
  generated_at: string;
  today: string;
  days_back: number;
  days_ahead: number;
  can_create: boolean;
  can_update: boolean;
  class_ids: string[];
  registers: OfflineRegister[];
  /** How the school takes attendance. Bundles saved before lesson
   *  registers lack these: read them through `attendanceMode` and friends
   *  in `roster.ts` (daily, no lessons). */
  mode?: AttendanceMode;
  /** May take any lesson's register, else only those whose teacher is one
   *  of `teacher_ids` (the caller's own teacher records). */
  any_lesson?: boolean;
  teacher_ids?: string[];
  lesson_registers?: OfflineLessonRegister[];
}

export interface ExamsBundle {
  generated_at: string;
  term: { id: string; name: string } | null;
  sheets: ScoreSheet[];
}

// ── Queue payloads (encrypted on the device) ─────────────────────────────────

export interface RegisterChange {
  classId: string;
  className: string;
  date: string;
  lines: OfflineLine[];
  notes: string | null;
  /** The register as the device last knew it: compared on the server. */
  baseExists: boolean;
  baseUpdatedAt: string | null;
  /** When it was first taken on the device (ISO, UTC). */
  recordedAt: string;
  /** Filled in when the server sent it back. */
  server?: RegisterSheet;
  missing?: { student_id: string; full_name: string }[];
  dropped?: string[];
  problem?: string;
}

/** A lesson's register taken or corrected on the device: the same fields as
 *  a day register, plus the lesson. */
export interface LessonChange extends Omit<RegisterChange, "server"> {
  periodId: string;
  periodName: string;
  classSubjectId: string;
  subject: string;
  /** Filled in when the server sent it back. */
  server?: LessonSheet;
}

export interface CellChange {
  assessment_id: string;
  student_id: string;
  /** null clears the cell. */
  status: ScoreStatus | null;
  score: number | null;
  remark: string | null;
  /** The cell as the device knew it before the change (null: empty). */
  base: ScoreCell | null;
}

export interface ScoreConflict {
  assessment_id: string;
  assessment_name: string;
  student_id: string;
  student_name: string;
  yours: ScoreCell | null;
  theirs: ScoreCell | null;
}

export interface ScoresChange {
  classSubjectId: string;
  termId: string;
  subject: string;
  className: string;
  termName: string;
  /** `${assessment_id}:${student_id}` → the change. */
  cells: Record<string, CellChange>;
  recordedAt: string;
  conflicts?: ScoreConflict[];
  problem?: string;
}

export interface SyncLogEntry {
  at: string;
  kind: "register" | "lesson" | "scores" | "download";
  title: string;
  date?: string;
  text: string;
  details: string[];
}
