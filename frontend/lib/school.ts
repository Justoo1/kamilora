/**
 * School data layer: students, guardians, classes, teachers, academic years
 * and the curriculum lists. Mirrors `backend/app/api/v1/school/schemas.py`.
 *
 * One label map per enum (CB-17): every list, badge and message uses these,
 * never the raw value.
 */

import { apiClient } from "@/lib/api-client";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";

const BASE = "/school";

/** Query string from an object, dropping empty values. */
function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface Ref {
  id: string;
  name: string;
}

export interface BulkDeleteFailure {
  id: string;
  label: string;
  reason: string;
}

export interface BulkDeleteResult {
  deleted: number;
  failed: BulkDeleteFailure[];
}

/** Column lengths, for `maxLength` on every input (CB-10). */
export const MAX_LEN = {
  yearName: 64,
  termName: 64,
  gradeName: 64,
  subjectName: 128,
  code: 20,
  programmeName: 128,
  department: 128,
  studentNumber: 32,
  personName: 100,
  email: 254,
  phone: 32,
  address: 255,
  city: 100,
  previousSchool: 200,
  longText: 5000,
  className: 64,
  room: 64,
  guardianName: 255,
  jobPosition: 128,
  enrollmentNotes: 500,
  schoolType: 64,
  schoolCode: 32,
  motto: 200,
  region: 100,
  search: 200,
  periodName: 64,
  closureName: 120,
  closureNote: 255,
  roomName: 64,
  roomNotes: 255,
} as const;

/** Tell an open Chatter panel to reload after a save (CB-25). */
export function refreshChatter(resModel: string, resId: string) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: { res_model: resModel, res_id: resId } }),
  );
}

export const STUDENT_RES_MODEL = "sch_students";
export const CLASS_RES_MODEL = "sch_classes";

// ── Vocabulary ────────────────────────────────────────────────────────────────

export type Gender = "male" | "female";
export const GENDER_LABELS: Record<Gender, string> = { male: "Male", female: "Female" };

export type StudentStatus = "active" | "graduated" | "transferred" | "withdrawn";
export const STUDENT_STATUS_LABELS: Record<StudentStatus, string> = {
  active: "Active",
  graduated: "Graduated",
  transferred: "Transferred",
  withdrawn: "Withdrawn",
};
export const STUDENT_STATUS_TONE: Record<StudentStatus, "good" | "neutral" | "info" | "warn"> = {
  active: "good",
  graduated: "info",
  transferred: "neutral",
  withdrawn: "warn",
};

export type GuardianRelationship =
  | "father"
  | "mother"
  | "guardian"
  | "grandparent"
  | "sibling"
  | "other";
export const RELATIONSHIP_LABELS: Record<GuardianRelationship, string> = {
  father: "Father",
  mother: "Mother",
  guardian: "Guardian",
  grandparent: "Grandparent",
  sibling: "Sibling",
  other: "Other",
};

export type EnrollmentStatus =
  | "active"
  | "promoted"
  | "repeated"
  | "moved"
  | "left"
  | "completed";
export const ENROLLMENT_STATUS_LABELS: Record<EnrollmentStatus, string> = {
  active: "Active",
  promoted: "Promoted",
  repeated: "Repeated",
  moved: "Moved class",
  left: "Left school",
  completed: "Completed",
};

export type YearState = "upcoming" | "active" | "completed";
export const YEAR_STATE_LABELS: Record<YearState, string> = {
  upcoming: "Upcoming",
  active: "In progress",
  completed: "Completed",
};

// ── Academic years ────────────────────────────────────────────────────────────

export interface Term {
  id: string;
  name: string;
  sequence: number;
  start_date: string;
  end_date: string;
  is_current: boolean;
  state: YearState;
}

export interface AcademicYear {
  id: string;
  name: string;
  start_date: string;
  end_date: string;
  is_current: boolean;
  state: YearState;
  terms: Term[];
  class_count: number;
  student_count: number;
}

export interface TermInput {
  id?: string | null;
  name: string;
  sequence: number;
  start_date: string;
  end_date: string;
}

export interface AcademicYearInput {
  name: string;
  start_date: string;
  end_date: string;
  is_current?: boolean;
  terms: TermInput[];
}

export const fetchAcademicYears = () => apiClient.get<AcademicYear[]>(`${BASE}/academic-years`);
export const fetchAcademicYear = (id: string) =>
  apiClient.get<AcademicYear>(`${BASE}/academic-years/${id}`);
export const createAcademicYear = (body: AcademicYearInput) =>
  apiClient.post<AcademicYear>(`${BASE}/academic-years`, body);
export const updateAcademicYear = (id: string, body: Partial<AcademicYearInput>) =>
  apiClient.patch<AcademicYear>(`${BASE}/academic-years/${id}`, body);
export const deleteAcademicYear = (id: string) =>
  apiClient.delete<void>(`${BASE}/academic-years/${id}`);
export const setCurrentYear = (id: string) =>
  apiClient.post<AcademicYear>(`${BASE}/academic-years/${id}/set-current`, {});
export const setCurrentTerm = (termId: string) =>
  apiClient.post<AcademicYear>(`${BASE}/terms/${termId}/set-current`, {});

// ── Grade levels ──────────────────────────────────────────────────────────────

export interface GradeLevel {
  id: string;
  name: string;
  sequence: number;
  is_active: boolean;
  class_count: number;
}

export interface GradeLevelInput {
  name: string;
  sequence: number;
  is_active: boolean;
}

export const fetchGradeLevels = (includeInactive = true) =>
  apiClient.get<GradeLevel[]>(`${BASE}/grade-levels${qs({ include_inactive: includeInactive })}`);
export const createGradeLevel = (body: GradeLevelInput) =>
  apiClient.post<GradeLevel>(`${BASE}/grade-levels`, body);
export const updateGradeLevel = (id: string, body: Partial<GradeLevelInput>) =>
  apiClient.patch<GradeLevel>(`${BASE}/grade-levels/${id}`, body);
export const deleteGradeLevel = (id: string) =>
  apiClient.delete<void>(`${BASE}/grade-levels/${id}`);

// ── Subjects ──────────────────────────────────────────────────────────────────

export interface Subject {
  id: string;
  name: string;
  code: string;
  description: string | null;
  is_core: boolean;
  is_active: boolean;
  programmes: Ref[];
  class_count: number;
}

export interface SubjectInput {
  name: string;
  code: string;
  description: string | null;
  is_core: boolean;
  is_active: boolean;
}

export interface SubjectListParams {
  q?: string;
  is_active?: boolean;
  is_core?: boolean;
  programme_id?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export const fetchSubjects = (p: SubjectListParams) =>
  apiClient.get<Page<Subject>>(`${BASE}/subjects${qs(p)}`);
export const fetchSubject = (id: string) => apiClient.get<Subject>(`${BASE}/subjects/${id}`);
export const createSubject = (body: SubjectInput) =>
  apiClient.post<Subject>(`${BASE}/subjects`, body);
export const updateSubject = (id: string, body: Partial<SubjectInput>) =>
  apiClient.patch<Subject>(`${BASE}/subjects/${id}`, body);
export const deleteSubject = (id: string) => apiClient.delete<void>(`${BASE}/subjects/${id}`);
export const bulkDeleteSubjects = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/subjects/bulk-delete`, { ids });
/** Every active subject, for pickers (a school has dozens, not thousands). */
export const fetchSubjectOptions = () =>
  fetchSubjects({ is_active: true, size: 100 }).then((p) => p.items);

// ── Programmes ────────────────────────────────────────────────────────────────

export interface Programme {
  id: string;
  name: string;
  code: string;
  department: string | null;
  description: string | null;
  is_active: boolean;
  subjects: Ref[];
  class_count: number;
}

export interface ProgrammeInput {
  name: string;
  code: string;
  department: string | null;
  description: string | null;
  is_active: boolean;
  subject_ids: string[];
}

export const fetchProgrammes = (q?: string) =>
  apiClient.get<Programme[]>(`${BASE}/programmes${qs({ q })}`);
export const fetchProgramme = (id: string) =>
  apiClient.get<Programme>(`${BASE}/programmes/${id}`);
export const createProgramme = (body: ProgrammeInput) =>
  apiClient.post<Programme>(`${BASE}/programmes`, body);
export const updateProgramme = (id: string, body: Partial<ProgrammeInput>) =>
  apiClient.patch<Programme>(`${BASE}/programmes/${id}`, body);
export const deleteProgramme = (id: string) =>
  apiClient.delete<void>(`${BASE}/programmes/${id}`);

// ── Teachers ──────────────────────────────────────────────────────────────────

export interface Teacher {
  id: string;
  employee_id: string;
  name: string;
  employee_number: string | null;
  work_email: string | null;
  department: string | null;
  is_active: boolean;
  notes: string | null;
  class_teacher_of: Ref[];
  teaches: string[];
}

export interface EmployeeOption {
  id: string;
  name: string;
  employee_number: string | null;
  is_teacher: boolean;
}

export interface TeacherListParams {
  q?: string;
  is_active?: boolean;
  sort?: string;
  page?: number;
  size?: number;
}

export const fetchTeachers = (p: TeacherListParams) =>
  apiClient.get<Page<Teacher>>(`${BASE}/teachers${qs(p)}`);
export const fetchTeacher = (id: string) => apiClient.get<Teacher>(`${BASE}/teachers/${id}`);
/** Active teachers, for the class teacher and subject teacher pickers. */
export const fetchTeacherOptions = () => apiClient.get<Ref[]>(`${BASE}/teachers/options`);
export const fetchEmployeeOptions = (q?: string) =>
  apiClient.get<EmployeeOption[]>(`${BASE}/teachers/employee-options${qs({ q, limit: 50 })}`);
export const createTeacher = (body: { employee_id: string; notes?: string | null }) =>
  apiClient.post<Teacher>(`${BASE}/teachers`, body);
export const updateTeacher = (id: string, body: { is_active?: boolean; notes?: string | null }) =>
  apiClient.patch<Teacher>(`${BASE}/teachers/${id}`, body);
export const deleteTeacher = (id: string) => apiClient.delete<void>(`${BASE}/teachers/${id}`);
export const bulkDeleteTeachers = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/teachers/bulk-delete`, { ids });

// ── Students ──────────────────────────────────────────────────────────────────

export interface CurrentClass {
  enrollment_id: string;
  class_id: string;
  name: string;
  academic_year: string;
}

export interface GuardianSummary {
  link_id: string;
  partner_id: string;
  name: string;
  relationship_type: GuardianRelationship;
  is_primary: boolean;
  is_emergency_contact: boolean;
  phone: string | null;
  mobile: string | null;
  email: string | null;
}

export interface EnrollmentHistoryItem {
  id: string;
  class_id: string;
  class_name: string;
  academic_year: string;
  grade_level: string;
  status: EnrollmentStatus;
  enrolled_on: string;
  ended_on: string | null;
  notes: string | null;
}

export interface StudentListItem {
  id: string;
  student_number: string;
  full_name: string;
  first_name: string;
  middle_name: string | null;
  last_name: string;
  gender: Gender | null;
  date_of_birth: string | null;
  admission_date: string | null;
  status: StudentStatus;
  current_class: CurrentClass | null;
  primary_guardian: string | null;
  /** Changes with the photo; null when the student has none. */
  photo_version?: string | null;
}

export interface Student extends StudentListItem {
  left_on: string | null;
  email: string | null;
  phone: string | null;
  address: string | null;
  city: string | null;
  previous_school: string | null;
  medical_notes: string | null;
  notes: string | null;
  guardians: GuardianSummary[];
  enrollments: EnrollmentHistoryItem[];
}

export interface StudentInput {
  student_number?: string | null;
  first_name: string;
  middle_name: string | null;
  last_name: string;
  gender: Gender | null;
  date_of_birth: string | null;
  admission_date: string | null;
  email: string | null;
  phone: string | null;
  address: string | null;
  city: string | null;
  previous_school: string | null;
  medical_notes: string | null;
  notes: string | null;
  /** Create only: enrol straight into this class. */
  class_id?: string | null;
  /** Update only. */
  status?: StudentStatus;
  left_on?: string | null;
}

export interface StudentListParams {
  q?: string;
  status?: StudentStatus;
  gender?: Gender;
  class_id?: string;
  grade_level_id?: string;
  without_class?: boolean;
  sort?: string;
  page?: number;
  size?: number;
}

export interface StudentOption {
  id: string;
  student_number: string;
  full_name: string;
  current_class: string | null;
}

export const fetchStudents = (p: StudentListParams) =>
  apiClient.get<Page<StudentListItem>>(`${BASE}/students${qs(p)}`);
export const fetchStudent = (id: string) => apiClient.get<Student>(`${BASE}/students/${id}`);
export const fetchStudentOptions = (p: { q?: string; not_in_year_id?: string; limit?: number }) =>
  apiClient.get<StudentOption[]>(`${BASE}/students/options${qs(p)}`);
export const createStudent = (body: StudentInput) =>
  apiClient.post<Student>(`${BASE}/students`, body);
export const updateStudent = (id: string, body: Partial<StudentInput>) =>
  apiClient.patch<Student>(`${BASE}/students/${id}`, body);
export const deleteStudent = (id: string) => apiClient.delete<void>(`${BASE}/students/${id}`);
export const bulkDeleteStudents = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/students/bulk-delete`, { ids });

export interface ImportRow {
  row_number: number;
  action: "create" | "error";
  label: string;
  errors: string[];
}

export interface ImportOutcome {
  total_rows: number;
  created: number;
  error_count: number;
  rows: ImportRow[];
}

export const STUDENT_IMPORT_TEMPLATE_PATH = `${BASE}/students/import/template`;
export const downloadStudentImportTemplate = () =>
  apiClient.getBlob(STUDENT_IMPORT_TEMPLATE_PATH);
export function checkStudentImport(file: File) {
  const form = new FormData();
  form.append("file", file);
  return apiClient.postForm<ImportOutcome>(`${BASE}/students/import/check`, form);
}
export function importStudents(file: File) {
  const form = new FormData();
  form.append("file", file);
  return apiClient.postForm<ImportOutcome>(`${BASE}/students/import`, form);
}

// ── Guardians ─────────────────────────────────────────────────────────────────

export interface NewGuardianContact {
  name: string;
  phone: string | null;
  mobile: string | null;
  email: string | null;
  address_line1: string | null;
  city: string | null;
  job_position: string | null;
}

export interface GuardianLinkInput {
  partner_id?: string | null;
  contact?: NewGuardianContact | null;
  relationship_type: GuardianRelationship;
  is_primary: boolean;
  is_emergency_contact: boolean;
}

export interface GuardianListItem {
  partner_id: string;
  name: string;
  phone: string | null;
  mobile: string | null;
  email: string | null;
  students: Ref[];
}

export const fetchGuardians = (p: { q?: string; sort?: string; page?: number; size?: number }) =>
  apiClient.get<Page<GuardianListItem>>(`${BASE}/guardians${qs(p)}`);
export const addGuardian = (studentId: string, body: GuardianLinkInput) =>
  apiClient.post<GuardianSummary[]>(`${BASE}/students/${studentId}/guardians`, body);
export const updateGuardian = (
  studentId: string,
  linkId: string,
  body: Partial<Pick<GuardianLinkInput, "relationship_type" | "is_primary" | "is_emergency_contact">>,
) => apiClient.patch<GuardianSummary[]>(`${BASE}/students/${studentId}/guardians/${linkId}`, body);
export const removeGuardian = (studentId: string, linkId: string) =>
  apiClient.delete<GuardianSummary[]>(`${BASE}/students/${studentId}/guardians/${linkId}`);

// ── Classes ───────────────────────────────────────────────────────────────────

export interface ClassSubject {
  id: string;
  subject: Ref;
  subject_code: string;
  is_core: boolean;
  teacher: Ref | null;
  periods_per_week: number | null;
  /** Of the periods per week, how many pairs are double periods. */
  double_periods: number;
  /** The room its lessons use; null = the class's room. */
  room: string | null;
}

/** The most double periods a class subject can ask for (the API's limit). */
export const MAX_DOUBLE_PERIODS = 30;

export interface ClassListItem {
  id: string;
  name: string;
  academic_year: Ref;
  academic_year_is_current: boolean;
  grade_level: Ref;
  programme: Ref | null;
  class_teacher: Ref | null;
  capacity: number | null;
  room: string | null;
  student_count: number;
}

export interface SchoolClass extends ClassListItem {
  subjects: ClassSubject[];
}

export interface ClassInput {
  name: string;
  academic_year_id: string;
  grade_level_id: string;
  programme_id: string | null;
  class_teacher_id: string | null;
  capacity: number | null;
  room: string | null;
}

export interface ClassSubjectInput {
  subject_id: string;
  teacher_id: string | null;
  periods_per_week: number | null;
  double_periods: number;
  room: string | null;
}

export interface ClassListParams {
  q?: string;
  academic_year_id?: string;
  grade_level_id?: string;
  programme_id?: string;
  class_teacher_id?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export interface ClassOption {
  id: string;
  name: string;
  academic_year: string;
  grade_level: string;
  student_count: number;
  capacity: number | null;
}

export interface ClassStudent {
  enrollment_id: string;
  student_id: string;
  student_number: string;
  full_name: string;
  gender: Gender | null;
  status: EnrollmentStatus;
  enrolled_on: string;
  ended_on: string | null;
  photo_version?: string | null;
}

export const fetchClasses = (p: ClassListParams) =>
  apiClient.get<Page<ClassListItem>>(`${BASE}/classes${qs(p)}`);
export const fetchClass = (id: string) => apiClient.get<SchoolClass>(`${BASE}/classes/${id}`);
export const fetchClassOptions = (p: { academic_year_id?: string; q?: string; limit?: number }) =>
  apiClient.get<ClassOption[]>(`${BASE}/classes/options${qs(p)}`);
/** A class named after each active grade level with none in the year yet
 *  (the set-up wizard's Classes step). */
export const createClassesPerLevel = (academicYearId: string) =>
  apiClient.post<PresetPopulateResult>(
    `${BASE}/classes/one-per-level?academic_year_id=${encodeURIComponent(academicYearId)}`,
    {},
  );
export const createClass = (body: ClassInput) =>
  apiClient.post<SchoolClass>(`${BASE}/classes`, body);
export const updateClass = (id: string, body: Partial<Omit<ClassInput, "academic_year_id">>) =>
  apiClient.patch<SchoolClass>(`${BASE}/classes/${id}`, body);
export const deleteClass = (id: string) => apiClient.delete<void>(`${BASE}/classes/${id}`);
export const bulkDeleteClasses = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/classes/bulk-delete`, { ids });
export const setClassSubjects = (id: string, rows: ClassSubjectInput[]) =>
  apiClient.put<SchoolClass>(`${BASE}/classes/${id}/subjects`, rows);
export const fetchClassStudents = (id: string, includePast = false) =>
  apiClient.get<ClassStudent[]>(
    `${BASE}/classes/${id}/students${qs({ include_past: includePast || undefined })}`,
  );

export interface EnrollmentResult {
  enrolled: number;
  failed: BulkDeleteFailure[];
}

export const enrollStudents = (
  classId: string,
  body: { student_ids: string[]; enrolled_on?: string | null },
) => apiClient.post<EnrollmentResult>(`${BASE}/classes/${classId}/enrollments`, body);

export type PromotionAction = "promote" | "repeat" | "complete";
export const PROMOTION_ACTION_LABELS: Record<PromotionAction, string> = {
  promote: "Promote to next class",
  repeat: "Repeat the year",
  complete: "Completed the school (graduate)",
};

export interface PromotionResult {
  moved: number;
  failed: BulkDeleteFailure[];
}

export const promoteClass = (
  classId: string,
  body: {
    action: PromotionAction;
    student_ids: string[];
    target_class_id?: string | null;
    effective_on?: string | null;
  },
) => apiClient.post<PromotionResult>(`${BASE}/classes/${classId}/promote`, body);

export const endEnrollment = (id: string, body: { ended_on?: string | null; notes?: string | null }) =>
  apiClient.post<void>(`${BASE}/enrollments/${id}/end`, body);
export const moveEnrollment = (
  id: string,
  body: { target_class_id: string; moved_on?: string | null },
) => apiClient.post<void>(`${BASE}/enrollments/${id}/move`, body);
export const deleteEnrollment = (id: string) =>
  apiClient.delete<void>(`${BASE}/enrollments/${id}`);

// ── Profile and dashboard ─────────────────────────────────────────────────────

export interface SchoolProfile {
  school_type: string | null;
  school_code: string | null;
  motto: string | null;
  region: string | null;
  district: string | null;
  established_year: number | null;
  /** The weekdays the school teaches, 0 = Monday … 6 = Sunday. */
  school_days: number[];
}

export const fetchSchoolProfile = () => apiClient.get<SchoolProfile>(`${BASE}/profile`);
export const saveSchoolProfile = (body: SchoolProfile) =>
  apiClient.put<SchoolProfile>(`${BASE}/profile`, body);

export interface SchoolDashboard {
  current_year: Ref | null;
  current_term: Ref | null;
  active_students: number;
  students_in_classes: number;
  students_without_class: number;
  class_count: number;
  teacher_count: number;
  by_gender: { male: number; female: number; unspecified: number };
  by_grade_level: { id: string; name: string; classes: number; students: number }[];
  /** The school is closed today. */
  closed_today: ClosureBrief | null;
  /** The next closures that start after today, soonest first. */
  upcoming_closures: ClosureBrief[];
}

export const fetchSchoolDashboard = () => apiClient.get<SchoolDashboard>(`${BASE}/dashboard`);

// ── Closures ──────────────────────────────────────────────────────────────────

/** A day or days the whole school is shut; both ends count. */
export interface ClosureBrief {
  id: string;
  name: string;
  /** "YYYY-MM-DD" */
  start_date: string;
  end_date: string;
}

export type ClosureState = "upcoming" | "current" | "past";
export const CLOSURE_STATE_LABELS: Record<ClosureState, string> = {
  upcoming: "Upcoming",
  current: "Closed now",
  past: "Past",
};

export type ClosureWhen = "upcoming" | "past" | "all";
export const CLOSURE_WHEN_LABELS: Record<ClosureWhen, string> = {
  upcoming: "Upcoming and current",
  past: "Past",
  all: "All closures",
};

export interface Closure extends ClosureBrief {
  note: string | null;
  /** Calendar days closed, both ends counted. */
  days: number;
  state: ClosureState;
}

export interface ClosureInput {
  name: string;
  start_date: string;
  end_date: string;
  note: string | null;
}

export interface ClosureListParams {
  q?: string;
  when?: ClosureWhen;
  date_from?: string;
  date_to?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export const fetchClosures = (p: ClosureListParams) =>
  apiClient.get<Page<Closure>>(`${BASE}/closures${qs(p)}`);
export const fetchClosure = (id: string) => apiClient.get<Closure>(`${BASE}/closures/${id}`);
export const createClosure = (body: ClosureInput) =>
  apiClient.post<Closure>(`${BASE}/closures`, body);
export const updateClosure = (id: string, body: Partial<ClosureInput>) =>
  apiClient.patch<Closure>(`${BASE}/closures/${id}`, body);
export const deleteClosure = (id: string) => apiClient.delete<void>(`${BASE}/closures/${id}`);
export const bulkDeleteClosures = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/closures/bulk-delete`, { ids });

/**
 * "Easter break 3 Apr – 10 Apr 2027" style text for a closure's days, through
 * the company date format: one date for a one-day closure.
 */
export function closureSpan(c: ClosureBrief, formatDate: (iso: string) => string): string {
  return c.start_date === c.end_date
    ? formatDate(c.start_date)
    : `${formatDate(c.start_date)} – ${formatDate(c.end_date)}`;
}

// ── Periods and timetable ─────────────────────────────────────────────────────

/** Weekday names by index, 0 = Monday … 6 = Sunday (the API's numbering). */
export const WEEKDAY_LABELS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
] as const;

/** "08:00:00" → "08:00": what a time input holds and what the grid shows. */
export const hm = (t: string) => t.slice(0, 5);

export interface Period {
  id: string;
  name: string;
  sequence: number;
  /** "HH:MM:SS" */
  start_time: string;
  end_time: string;
  is_break: boolean;
  is_active: boolean;
  /** Lessons placed in this period, in every term. */
  lesson_count: number;
}

export interface PeriodInput {
  name: string;
  sequence: number;
  start_time: string;
  end_time: string;
  is_break: boolean;
  is_active: boolean;
}

export const fetchPeriods = () => apiClient.get<Period[]>(`${BASE}/periods`);
export const createPeriod = (body: PeriodInput) => apiClient.post<Period>(`${BASE}/periods`, body);
export const updatePeriod = (id: string, body: Partial<PeriodInput>) =>
  apiClient.patch<Period>(`${BASE}/periods/${id}`, body);
export const deletePeriod = (id: string) => apiClient.delete<void>(`${BASE}/periods/${id}`);

/** A ready-made school day: Primary, JHS or SHS. */
export type PeriodPresetKey = "primary" | "jhs" | "shs";

export const PERIOD_PRESET_LABELS: Record<PeriodPresetKey, string> = {
  primary: "Primary",
  jhs: "JHS",
  shs: "SHS",
};

export interface PresetPeriod {
  name: string;
  sequence: number;
  /** "HH:MM:SS" */
  start_time: string;
  end_time: string;
  is_break: boolean;
}

export interface PeriodPreset {
  key: PeriodPresetKey;
  label: string;
  description: string;
  periods: PresetPeriod[];
}

export interface PeriodPresets {
  presets: PeriodPreset[];
  /** Levels read from the school type and grade level names, lowest first. */
  detected_levels: PeriodPresetKey[];
  /** The preset to offer first (the highest level found), or null. */
  recommended: PeriodPresetKey | null;
  /** Where the levels were read from. */
  reason: string | null;
  /** The school's periods now: populating replaces them. */
  existing: number;
  /** Of those, how many have lessons (then populating is refused). */
  in_use: number;
}

export interface PeriodPopulateInput {
  preset: PeriodPresetKey;
  /** "HH:MM": move the whole day so the first period starts here. */
  start_time?: string;
  /** Required when the school already has periods. */
  replace?: boolean;
}

export const fetchPeriodPresets = () =>
  apiClient.get<PeriodPresets>(`${BASE}/periods/presets`);
export const populatePeriods = (body: PeriodPopulateInput) =>
  apiClient.post<Period[]>(`${BASE}/periods/populate`, body);

// ── Ready-made grade levels, programmes and closures ──────────────────────────

/** A config list that can be filled from the ready-made Ghanaian lists. */
export type SetupPresetKind = "grade-levels" | "programmes" | "closures";

export type PresetItemStatus = "new" | "exists" | "blocked";

export interface PresetItem {
  key: string;
  label: string;
  detail: string | null;
  /** new: can be added; exists: already there; blocked: can't be (see reason). */
  status: PresetItemStatus;
  reason: string | null;
  /** Something to check before relying on it (an Eid's date). */
  note: string | null;
  /** Ticked to start with: it fits the school and can be added. */
  suggested: boolean;
  /** A closure's dates (ISO), shown in the company's format. */
  start?: string | null;
  end?: string | null;
  /** A closure that falls in no term of the year. */
  outside_terms?: boolean;
}

export interface PresetGroup {
  key: string;
  label: string;
  description: string;
  items: PresetItem[];
}

export interface PresetCatalog {
  groups: PresetGroup[];
  detected_levels: PeriodPresetKey[];
  reason: string | null;
  /** Closures only: the academic year the dates are for. */
  academic_year: { id: string; name: string } | null;
}

export interface PresetPopulateResult {
  created: string[];
  skipped: { label: string; reason: string }[];
}

export const fetchSetupPresets = (kind: SetupPresetKind, academicYearId?: string) =>
  apiClient.get<PresetCatalog>(
    `${BASE}/${kind}/presets${academicYearId ? `?academic_year_id=${encodeURIComponent(academicYearId)}` : ""}`,
  );
export const populateSetupPresets = (
  kind: SetupPresetKind,
  body: { items: string[]; academic_year_id?: string },
) => apiClient.post<PresetPopulateResult>(`${BASE}/${kind}/populate`, body);

export interface TimetableTerm {
  id: string;
  name: string;
  academic_year_id: string;
  academic_year: string;
  start_date: string;
  end_date: string;
}

export interface TimetableSlot {
  id: string;
  class_id: string;
  class_name: string;
  term_id: string;
  weekday: number;
  weekday_label: string;
  period_id: string;
  period_name: string;
  period_sequence: number;
  start_time: string;
  end_time: string;
  class_subject_id: string;
  subject_id: string;
  subject_name: string;
  subject_code: string;
  teacher_id: string | null;
  teacher_name: string | null;
  room: string | null;
  /** Kept where it is when the term's timetable is generated. */
  pinned: boolean;
  /** The lesson's teacher can't teach at this time (allowed, but marked). */
  teacher_unavailable: boolean;
}

export interface PeriodsPlaced {
  class_subject_id: string;
  subject: Ref;
  subject_code: string;
  teacher: Ref | null;
  periods_per_week: number | null;
  placed: number;
  double_periods: number;
  room: string | null;
}

export interface Timetable {
  term: TimetableTerm;
  /** The class, teacher or room the view is of ("" for "mine" when not a teacher). */
  title: string;
  /** The grid's columns, 0 = Monday. */
  school_days: number[];
  slots: TimetableSlot[];
  /** Class view only. */
  summary: PeriodsPlaced[];
  calendar_published: boolean;
  /** The term's lessons changed after its last publish to Calendar. */
  calendar_needs_publish: boolean;
  /** When the term was last published to Calendar; null if never. */
  calendar_published_at: string | null;
  /** The teacher the view is of: the teacher view, or "mine" for a teacher. */
  teacher_id: string | null;
  /** Closures in the term, first first: no lessons on those days. */
  closures: ClosureBrief[];
}

export type TimetableView = "class" | "teacher" | "room";
export const TIMETABLE_VIEW_LABELS: Record<TimetableView, string> = {
  class: "Class",
  teacher: "Teacher",
  room: "Room",
};

/** Exactly one of class, teacher or room. */
export interface TimetableParams {
  term_id: string;
  class_id?: string;
  teacher_id?: string;
  room?: string;
}

// ── Rooms ─────────────────────────────────────────────────────────────────────

/** The most seats a room can have (the API's limit). */
export const MAX_ROOM_SEATS = 10_000;

/** A room in the register. Exam sittings pick from here; classes and
 *  lessons still keep their room as text. */
export interface Room {
  id: string;
  name: string;
  /** Blank: not counted. */
  seats: number | null;
  is_active: boolean;
  notes: string | null;
  /** Exam sittings that use the room: it can't be deleted while > 0. */
  used_by: number;
  created_at: string;
  updated_at: string | null;
}

export interface RoomInput {
  name: string;
  seats: number | null;
  is_active: boolean;
  notes: string | null;
}

export interface RoomListParams {
  q?: string;
  active?: boolean;
  sort?: string;
  page?: number;
  size?: number;
}

export const fetchRooms = (p: RoomListParams) =>
  apiClient.get<Page<Room>>(`${BASE}/rooms${qs(p)}`);
export const createRoom = (body: RoomInput) => apiClient.post<Room>(`${BASE}/rooms`, body);
export const updateRoom = (id: string, body: Partial<RoomInput>) =>
  apiClient.patch<Room>(`${BASE}/rooms/${id}`, body);
export const deleteRoom = (id: string) => apiClient.delete<void>(`${BASE}/rooms/${id}`);
export const bulkDeleteRooms = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/rooms/bulk-delete`, { ids });
/** Add every room typed on a class or a lesson that the register lacks. */
export const addRoomsInUse = () =>
  apiClient.post<{ added: number; names: string[] }>(`${BASE}/rooms/add-in-use`, {});

/** The register's active rooms and the rooms named on classes and lessons
 *  (a term's, or every year's), spelled as first stored, case and spacing
 *  folded together. */
export const fetchRoomOptions = (p: { term_id?: string; q?: string; limit?: number }) =>
  apiClient.get<string[]>(`${BASE}/rooms/options${qs(p)}`);

export const fetchTimetable = (p: TimetableParams) =>
  apiClient.get<Timetable>(`${BASE}/timetable${qs(p)}`);
/** The signed-in teacher's own lessons; the current term when none is given. */
export const fetchMyTimetable = (termId?: string) =>
  apiClient.get<Timetable>(`${BASE}/timetable/mine${qs({ term_id: termId })}`);

/**
 * One lesson of a class's grid. Leave `teacher_id` out for the class subject's
 * teacher and `room` out for the class's room; `null` means none.
 */
export interface TimetableSlotInput {
  weekday: number;
  period_id: string;
  class_subject_id: string;
  teacher_id?: string | null;
  room?: string | null;
  /** Leave out to keep the lesson's current pin. */
  pinned?: boolean;
}

export const saveClassTimetable = (classId: string, termId: string, rows: TimetableSlotInput[]) =>
  apiClient.put<Timetable>(`${BASE}/classes/${classId}/timetable${qs({ term_id: termId })}`, rows);

export interface TimetableCopyItem {
  class_id: string;
  class_name: string;
  lessons: number;
  reason: string | null;
}

export interface TimetableCopyResult {
  copied: TimetableCopyItem[];
  skipped: TimetableCopyItem[];
}

export const copyTimetable = (
  termId: string,
  body: { source_term_id: string; class_ids?: string[] | null },
) => apiClient.post<TimetableCopyResult>(`${BASE}/terms/${termId}/timetable/copy`, body);

export interface PublishSkipped {
  slot_id: string;
  class_name: string;
  weekday_label: string;
  period_name: string;
  subject_name: string;
  teacher_name: string | null;
  reason: string;
}

export interface TimetablePublishResult {
  term: Ref;
  lessons_published: number;
  events_created: number;
  teachers: number;
  events_removed: number;
  skipped: PublishSkipped[];
}

export const publishTimetable = (termId: string) =>
  apiClient.post<TimetablePublishResult>(`${BASE}/terms/${termId}/timetable/publish`, {});

// ── Teaching times ────────────────────────────────────────────────────────────

/** A time in the week: `weekday` (0 = Monday) in `period_id`. */
export interface TeacherTime {
  weekday: number;
  period_id: string;
}

export interface TeacherTimes {
  teacher: Ref;
  /** The times the teacher can't teach. */
  unavailable: TeacherTime[];
  /** Their lessons in the current term already at those times. */
  lessons_then: string[];
}

export const fetchTeacherTimes = (teacherId: string) =>
  apiClient.get<TeacherTimes>(`${BASE}/teachers/${teacherId}/times`);
export const saveTeacherTimes = (teacherId: string, unavailable: TeacherTime[]) =>
  apiClient.put<TeacherTimes>(`${BASE}/teachers/${teacherId}/times`, { unavailable });

// ── Generating a term's timetable ─────────────────────────────────────────────

export type Importance = "off" | "low" | "normal" | "high";
export const IMPORTANCE_LABELS: Record<Importance, string> = {
  off: "Off",
  low: "Low",
  normal: "Normal",
  high: "High",
};

export type SoftRule = "doubles" | "spread" | "even_days" | "teacher_gaps" | "class_gaps";
export const SOFT_RULE_LABELS: Record<SoftRule, string> = {
  doubles: "Double periods where asked",
  spread: "A subject spread over the week",
  even_days: "A class's lessons spread evenly over its days",
  teacher_gaps: "Few gaps in teachers' days",
  class_gaps: "Classes' free periods at the start or end of the day",
};
export const SOFT_RULES: SoftRule[] = ["doubles", "spread", "even_days", "teacher_gaps", "class_gaps"];

/** Seconds a run may take (the API's limits). */
export const GENERATE_MIN_SECONDS = 30;
export const GENERATE_MAX_SECONDS = 300;
/** The most lessons of one subject a day the daily limit can be set to. */
export const MAX_PER_DAY_LIMIT = 10;

export interface GenerateOptions extends Record<SoftRule, Importance> {
  /** Every class of the term's year when null. */
  class_ids: string[] | null;
  time_limit: number;
  max_per_day: number;
  /** Replace the term's proposal waiting to be accepted. */
  replace?: boolean;
}

export interface GenerateProblem {
  message: string;
  blocking: boolean;
  class_id: string | null;
  teacher_id: string | null;
}

export interface GenerateClass {
  id: string;
  name: string;
  /** Lessons its subjects ask for in a week. */
  lessons: number;
  pinned: number;
  /** Periods in its week. */
  periods: number;
  /** Lessons it has in the term now. */
  placed: number;
}

export interface GenerateCheck {
  term: TimetableTerm;
  classes: GenerateClass[];
  problems: GenerateProblem[];
  warnings: GenerateProblem[];
  periods_per_day: number;
  school_days: number[];
}

export interface RunReport {
  lessons_placed: number;
  pinned_kept: number;
  doubles_asked: number;
  doubles_given: number;
  doubles_short: string[];
  subjects_crowded: string[];
  /** Classes with a day fuller or emptier than an even week (absent on older runs). */
  uneven_days?: string[];
  teacher_gaps: number;
  teacher_gap_days: string[];
  class_gaps: number;
  class_gap_days: string[];
  best_possible: boolean;
}

export type TimetableRunState = "queued" | "running" | "done" | "failed";
export const RUN_STATE_LABELS: Record<TimetableRunState, string> = {
  queued: "Waiting to start",
  running: "Generating",
  done: "Ready to review",
  failed: "Failed",
};

export interface TimetableRun {
  id: string;
  term_id: string;
  status: TimetableRunState;
  classes: Ref[];
  options: Partial<GenerateOptions>;
  requested_by: Ref | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  /** When nothing fits: the rules that can't all hold together. */
  conflicts: string[];
  report: RunReport | null;
  /** The chosen classes' lessons, pinned ones included. */
  slots: TimetableSlot[];
  school_days: number[];
  /** What it was made from changed since: it can't be accepted. */
  stale: boolean;
}

export interface AcceptResult {
  classes: TimetableCopyItem[];
  needs_publish: boolean;
}

const genBase = (termId: string) => `${BASE}/terms/${termId}/timetable/generate`;

export const fetchGenerateCheck = (
  termId: string,
  p: { class_ids?: string[] | null; max_per_day?: number },
) => {
  const search = new URLSearchParams();
  for (const id of p.class_ids ?? []) search.append("class_ids", id);
  if (p.max_per_day != null) search.set("max_per_day", String(p.max_per_day));
  const query = search.toString();
  return apiClient.get<GenerateCheck>(`${genBase(termId)}/check${query ? `?${query}` : ""}`);
};
export const fetchGenerateRun = (termId: string) =>
  apiClient.get<TimetableRun | null>(`${genBase(termId)}/run`);
export const startGenerate = (termId: string, body: GenerateOptions) =>
  apiClient.post<TimetableRun>(genBase(termId), body);
export const acceptGenerate = (termId: string, runId: string) =>
  apiClient.post<AcceptResult>(`${genBase(termId)}/accept`, { run_id: runId });
export const discardGenerate = (termId: string) =>
  apiClient.delete<void>(`${genBase(termId)}/run`);

/** Terms of every year as picker options, newest year first, the current one marked. */
export function termOptions(years: AcademicYear[]): { value: string; label: string }[] {
  return years.flatMap((y) =>
    y.terms.map((t) => ({
      value: t.id,
      label: `${t.name} · ${y.name}${t.is_current ? " (current)" : ""}`,
    })),
  );
}

/** The term to open on: the current one, else the current year's first, else any. */
export function defaultTermId(years: AcademicYear[]): string {
  const all = years.flatMap((y) => y.terms);
  return (
    all.find((t) => t.is_current)?.id ??
    years.find((y) => y.is_current)?.terms[0]?.id ??
    all[0]?.id ??
    ""
  );
}

// ── Electives ─────────────────────────────────────────────────────────────────
// A core subject is taken by everyone in the class; an elective only by the
// students linked to it (`sch_student_subjects`). Exams reads these links to
// decide who is on an elective's score sheet and report.

export interface ElectiveStudent extends Ref {
  student_number: string;
}

export interface ClassElective {
  class_subject_id: string;
  subject: Ref;
  teacher: Ref | null;
  students: ElectiveStudent[];
}

export interface StudentElective {
  class_subject_id: string;
  subject: Ref;
  teacher: Ref | null;
  taken: boolean;
}

/** The electives of the student's current class, and which they take.
 *  No class: `school_class` is null and there is nothing to choose. */
export interface StudentElectives {
  school_class: Ref | null;
  academic_year: Ref | null;
  electives: StudentElective[];
}

export const getClassElectives = (classId: string) =>
  apiClient.get<ClassElective[]>(`${BASE}/classes/${classId}/electives`);
export const setClassElectiveStudents = (
  classId: string,
  classSubjectId: string,
  studentIds: string[],
) =>
  apiClient.put<ClassElective[]>(`${BASE}/classes/${classId}/electives/${classSubjectId}`, {
    student_ids: studentIds,
  });
export const getStudentElectives = (studentId: string) =>
  apiClient.get<StudentElectives>(`${BASE}/students/${studentId}/electives`);
export const setStudentElectives = (studentId: string, classSubjectIds: string[]) =>
  apiClient.put<StudentElectives>(`${BASE}/students/${studentId}/electives`, {
    class_subject_ids: classSubjectIds,
  });

// ── Photos and ID cards ───────────────────────────────────────────────────────

export type PhotoSize = "thumb" | "full";

/** Accepted photo files, matching `services/photos.py`. */
export const PHOTO_ACCEPT = "image/jpeg,image/png,image/webp";
export const PHOTO_MAX_BYTES = 10 * 1024 * 1024;

export const fetchStudentPhoto = (id: string, size: PhotoSize, version: string) =>
  apiClient.getBlob(`${BASE}/students/${id}/photo${qs({ size, v: version })}`);

export function uploadStudentPhoto(id: string, file: Blob, name = "photo.jpg") {
  const form = new FormData();
  form.append("file", file, name);
  return apiClient.putForm<Student>(`${BASE}/students/${id}/photo`, form);
}

export const removeStudentPhoto = (id: string) =>
  apiClient.delete<Student>(`${BASE}/students/${id}/photo`);

export interface PhotoMatch {
  name: string;
  student_id: string | null;
  student_number: string | null;
  full_name: string | null;
  status: StudentStatus | null;
  has_photo: boolean;
  photo_version?: string | null;
}

export const fetchPhotoMatches = (names: string[]) =>
  apiClient.post<PhotoMatch[]>(`${BASE}/students/photo-matches`, { names });

export const fetchStudentIdCard = (id: string) =>
  apiClient.getBlob(`${BASE}/students/${id}/id-card`);
export const fetchClassIdCards = (id: string) =>
  apiClient.getBlob(`${BASE}/classes/${id}/id-cards`);

/** Why a picked file can't be a photo, or null. Mirrors the server's rules. */
export function photoFileProblem(file: { name: string; type: string; size: number }): string | null {
  const name = file.name.toLowerCase();
  if (/\.(heic|heif)$/.test(name) || /heic|heif/.test(file.type)) {
    return "This is an HEIC photo (an iPhone's own format). Save it as JPEG first.";
  }
  const typed = ["image/jpeg", "image/png", "image/webp"].includes(file.type);
  const named = /\.(jpe?g|png|webp)$/.test(name);
  if (!typed && !named) return "Use a JPEG, PNG or WebP image.";
  if (file.size === 0) return "The file is empty.";
  if (file.size > PHOTO_MAX_BYTES) {
    return `The photo is ${(file.size / 1024 / 1024).toFixed(1)} MB; the most is 10 MB.`;
  }
  return null;
}

// ── Year end ──────────────────────────────────────────────────────────────────

export interface YearEndYears {
  from_year_id: string;
  to_year_id: string;
}

export interface YearEndSkipped {
  name: string;
  reason: string;
}

export interface YearEndDone {
  class_id: string;
  name: string;
  lessons?: number | null;
}

export type YearEndStatus = "create" | "exists" | "skip";
export type YearEndTimetableStatus = "copy" | "exists" | "skip";

export interface YearEndClassItem {
  class_id: string;
  name: string;
  grade_level: string;
  programme: string | null;
  class_teacher: string | null;
  room: string | null;
  capacity: number | null;
  subject_count: number;
  student_count: number;
  status: YearEndStatus;
  reason: string | null;
  existing_class_id: string | null;
  notes: string[];
}

export interface YearEndClassesPreview {
  from_year: string;
  to_year: string;
  classes: YearEndClassItem[];
}

export interface YearEndClassesResult {
  created: YearEndDone[];
  skipped: YearEndSkipped[];
}

export interface YearEndTimetableItem {
  class_id: string;
  name: string;
  from_class: string;
  source_term: string | null;
  lessons: number;
  status: YearEndTimetableStatus;
  reason: string | null;
}

export interface YearEndTimetablePreview {
  from_year: string;
  to_year: string;
  term_id: string | null;
  term: string | null;
  classes: YearEndTimetableItem[];
}

export interface YearEndTimetableResult {
  term: string;
  copied: YearEndDone[];
  skipped: YearEndSkipped[];
}

export interface YearEndTargetClass {
  id: string;
  name: string;
  grade_level_id: string;
  grade_level: string;
  grade_sequence: number;
  programme: string | null;
  capacity: number | null;
  student_count: number;
}

export interface YearEndPromotionStudent {
  student_id: string;
  student_number: string;
  full_name: string;
  gender: Gender | null;
  photo_version?: string | null;
}

export interface YearEndPromotionClass {
  class_id: string;
  name: string;
  grade_level: string;
  grade_sequence: number;
  next_grade_level: string | null;
  action: PromotionAction;
  target_class_id: string | null;
  repeat_class_id: string | null;
  note: string | null;
  students: YearEndPromotionStudent[];
}

export interface YearEndPromotionPreview {
  from_year: string;
  to_year: string;
  classes: YearEndPromotionClass[];
  targets: YearEndTargetClass[];
}

export interface YearEndMove {
  student_id: string;
  class_id: string;
  action: PromotionAction;
  target_class_id: string | null;
}

const yearsQs = (y: YearEndYears) => qs(y);

export const fetchYearEndClasses = (y: YearEndYears) =>
  apiClient.get<YearEndClassesPreview>(`${BASE}/year-end/classes${yearsQs(y)}`);
export const copyYearEndClasses = (y: YearEndYears, classIds: string[]) =>
  apiClient.post<YearEndClassesResult>(`${BASE}/year-end/classes`, { ...y, class_ids: classIds });
export const fetchYearEndTimetables = (y: YearEndYears) =>
  apiClient.get<YearEndTimetablePreview>(`${BASE}/year-end/timetables${yearsQs(y)}`);
export const copyYearEndTimetables = (y: YearEndYears, classIds: string[]) =>
  apiClient.post<YearEndTimetableResult>(`${BASE}/year-end/timetables`, {
    ...y,
    class_ids: classIds,
  });
export const fetchYearEndPromotion = (y: YearEndYears) =>
  apiClient.get<YearEndPromotionPreview>(`${BASE}/year-end/promotion${yearsQs(y)}`);
export const promoteSchool = (y: YearEndYears, moves: YearEndMove[]) =>
  apiClient.post<PromotionResult>(`${BASE}/year-end/promotion`, { ...y, moves });
