/**
 * Exams data layer: configuration (weights, assessment types, grading
 * scales, comment bank), assessments, the score sheet of a class subject
 * for a term, results (broadsheet, a student's results) and term reports.
 * Mirrors `backend/app/api/v1/exams/schemas.py`.
 *
 * Marks arrive as numbers already rounded the way they print: scores 2 dp,
 * class score / exam score / total 1 dp, averages 2 dp. `formatMark` is the
 * one way to show them.
 */

import { apiClient } from "@/lib/api-client";
import type { BulkDeleteResult, Page, Ref } from "@/lib/school";

export type { BulkDeleteFailure, BulkDeleteResult, Page, Ref } from "@/lib/school";

const BASE = "/exams";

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

/** Chatter models (audit trails). */
export const ASSESSMENT_RES_MODEL = "exm_assessments";
export const REPORT_SET_RES_MODEL = "exm_report_sets";
export const SCALE_RES_MODEL = "exm_grading_scales";

/** Column lengths and bounds, for `maxLength`/`max` on inputs (CB-07, CB-10). */
export const EXM_LIMITS = {
  typeName: 64,
  scaleName: 64,
  scaleDescription: 255,
  grade: 8,
  interpretation: 64,
  assessmentName: 100,
  assessmentDescription: 500,
  maxMarks: 1000,
  remark: 255,
  comment: 500,
  rating: 100,
  reason: 500,
  bestOf: 20,
  search: 200,
} as const;

// ── Vocabulary ────────────────────────────────────────────────────────────────

export type Component = "class_score" | "exam";
export const COMPONENTS: Component[] = ["class_score", "exam"];
export const COMPONENT_LABELS: Record<Component, string> = {
  class_score: "Class score",
  exam: "Exam score",
};

export type ScoreStatus = "scored" | "absent" | "exempt";
export const SCORE_STATUS_LABELS: Record<ScoreStatus, string> = {
  scored: "Scored",
  absent: "Absent",
  exempt: "Exempt",
};
/** How a non-mark score prints in a cell and in the Excel file. */
export const SCORE_STATUS_SHORT: Record<Exclude<ScoreStatus, "scored">, string> = {
  absent: "ABS",
  exempt: "EX",
};

export type ReportStatus = "draft" | "published";
export const REPORT_STATUS_LABELS: Record<ReportStatus, string> = {
  draft: "Draft",
  published: "Published",
};

export type CommentKind = "class_teacher" | "head";
export const COMMENT_KINDS: CommentKind[] = ["class_teacher", "head"];
export const COMMENT_KIND_LABELS: Record<CommentKind, string> = {
  class_teacher: "Class teacher",
  head: "Head teacher",
};

/** "14", "14.5", "14.25", or "—" for nothing. Never pads zeros (CB-09). */
export function formatMark(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return String(Number(value.toFixed(2)));
}

/** "1st", "2nd", "3rd", "11th", "22nd"; "—" for none. */
export function ordinal(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  const tens = n % 100;
  if (tens >= 11 && tens <= 13) return `${n}th`;
  switch (n % 10) {
    case 1:
      return `${n}st`;
    case 2:
      return `${n}nd`;
    case 3:
      return `${n}rd`;
    default:
      return `${n}th`;
  }
}

// ── Settings ──────────────────────────────────────────────────────────────────

export interface ExamSettings {
  class_score_weight: number;
  exam_weight: number;
  pass_mark: number;
  default_scale: Ref | null;
  /** Print the student's School photo on report cards. */
  report_card_photos?: boolean;
}

export interface ExamSettingsInput {
  class_score_weight: number;
  exam_weight: number;
  pass_mark: number;
  default_scale_id: string | null;
  report_card_photos?: boolean;
}

export const getSettings = () => apiClient.get<ExamSettings>(`${BASE}/settings`);
export const updateSettings = (body: ExamSettingsInput) =>
  apiClient.put<ExamSettings>(`${BASE}/settings`, body);

// ── Assessment types ──────────────────────────────────────────────────────────

export interface AssessmentType {
  id: string;
  name: string;
  component: Component;
  sequence: number;
  is_active: boolean;
  assessment_count: number;
}

export interface AssessmentTypeInput {
  name: string;
  component: Component;
  sequence?: number;
  is_active?: boolean;
}

export const listAssessmentTypes = (includeInactive = false) =>
  apiClient.get<AssessmentType[]>(
    `${BASE}/assessment-types${qs({ include_inactive: includeInactive || undefined })}`,
  );
export const createAssessmentType = (body: AssessmentTypeInput) =>
  apiClient.post<AssessmentType>(`${BASE}/assessment-types`, body);
export const updateAssessmentType = (id: string, body: Partial<AssessmentTypeInput>) =>
  apiClient.patch<AssessmentType>(`${BASE}/assessment-types/${id}`, body);
export const deleteAssessmentType = (id: string) =>
  apiClient.delete<void>(`${BASE}/assessment-types/${id}`);

// ── Grading scales ────────────────────────────────────────────────────────────

export interface GradeBand {
  id: string;
  grade: string;
  min_score: number;
  /** The next band's minimum less 0.01, or 100 for the top band. */
  max_score: number;
  interpretation: string | null;
  points: number | null;
}

export interface GradeBandInput {
  grade: string;
  min_score: number;
  interpretation?: string | null;
  points?: number | null;
}

export interface GradingScaleListItem {
  id: string;
  name: string;
  description: string | null;
  bands: GradeBand[];
  grade_levels: Ref[];
  is_default: boolean;
  show_aggregate: boolean;
}

export interface GradingScale extends GradingScaleListItem {
  aggregate_subjects: Ref[];
  aggregate_best_of: number;
}

export interface GradingScaleInput {
  name: string;
  description?: string | null;
  bands: GradeBandInput[];
  grade_level_ids: string[];
  show_aggregate: boolean;
  aggregate_subject_ids: string[];
  aggregate_best_of: number;
  is_default: boolean;
}

/** Each band's top, as the server prints it: the next band's minimum less
 *  0.01, the top band 100. Bands in any order; returns them highest first. */
export function bandRanges<T extends { min_score: number }>(
  bands: T[],
): (T & { max_score: number })[] {
  const sorted = [...bands].sort((a, b) => b.min_score - a.min_score);
  return sorted.map((band, i) => ({
    ...band,
    max_score: i === 0 ? 100 : Number((sorted[i - 1].min_score - 0.01).toFixed(2)),
  }));
}

export const listGradingScales = () =>
  apiClient.get<GradingScaleListItem[]>(`${BASE}/grading-scales`);
export const getGradingScale = (id: string) =>
  apiClient.get<GradingScale>(`${BASE}/grading-scales/${id}`);
export const createGradingScale = (body: GradingScaleInput) =>
  apiClient.post<GradingScale>(`${BASE}/grading-scales`, body);
export const updateGradingScale = (id: string, body: GradingScaleInput) =>
  apiClient.put<GradingScale>(`${BASE}/grading-scales/${id}`, body);
export const deleteGradingScale = (id: string) =>
  apiClient.delete<void>(`${BASE}/grading-scales/${id}`);

// ── Comment bank ──────────────────────────────────────────────────────────────

export interface CommentTemplate {
  id: string;
  kind: CommentKind;
  min_average: number;
  max_average: number;
  body: string;
  is_active: boolean;
}

export interface CommentTemplateInput {
  kind: CommentKind;
  min_average: number;
  max_average: number;
  body: string;
  is_active?: boolean;
}

export const listCommentTemplates = (p: { kind?: CommentKind; include_inactive?: boolean } = {}) =>
  apiClient.get<CommentTemplate[]>(`${BASE}/comment-templates${qs(p)}`);
export const createCommentTemplate = (body: CommentTemplateInput) =>
  apiClient.post<CommentTemplate>(`${BASE}/comment-templates`, body);
export const updateCommentTemplate = (id: string, body: Partial<CommentTemplateInput>) =>
  apiClient.patch<CommentTemplate>(`${BASE}/comment-templates/${id}`, body);
export const deleteCommentTemplate = (id: string) =>
  apiClient.delete<void>(`${BASE}/comment-templates/${id}`);

// ── Class subjects (pickers) ──────────────────────────────────────────────────

export interface ClassSubjectOption {
  id: string;
  /** "Primary 3A · Mathematics". */
  name: string;
  school_class: Ref;
  subject: Ref;
  academic_year: Ref;
  teacher: Ref | null;
  is_elective: boolean;
  /** Whether the caller may set assessments and enter scores for it. */
  can_score: boolean;
}

export const listClassSubjectOptions = (
  p: { term_id?: string; academic_year_id?: string; class_id?: string; mine?: boolean } = {},
) =>
  apiClient.get<ClassSubjectOption[]>(
    `${BASE}/class-subjects/options${qs({ ...p, mine: p.mine || undefined })}`,
  );

// ── Assessments ───────────────────────────────────────────────────────────────

export interface Assessment {
  id: string;
  name: string;
  school_class: Ref;
  class_subject_id: string;
  subject: Ref;
  term: Ref;
  academic_year: Ref;
  type: Ref;
  component: Component;
  date: string | null;
  max_marks: number;
  description: string | null;
  teacher: Ref | null;
  scores_entered: number;
  scores_expected: number;
  /** The class's term reports are published: read-only until reopened. */
  locked: boolean;
  can_edit: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface AssessmentInput {
  class_subject_id: string;
  term_id: string;
  type_id: string;
  name: string;
  date?: string | null;
  max_marks: number;
  description?: string | null;
}

export type AssessmentPatch = Partial<Omit<AssessmentInput, "class_subject_id" | "term_id">>;

export interface AssessmentListParams {
  q?: string;
  class_id?: string;
  class_subject_id?: string;
  subject_id?: string;
  term_id?: string;
  academic_year_id?: string;
  type_id?: string;
  mine?: boolean;
  sort?: string;
  page?: number;
  size?: number;
}

export const listAssessments = (p: AssessmentListParams = {}) =>
  apiClient.get<Page<Assessment>>(`${BASE}/assessments${qs({ ...p, mine: p.mine || undefined })}`);
export const getAssessment = (id: string) => apiClient.get<Assessment>(`${BASE}/assessments/${id}`);
export const createAssessment = (body: AssessmentInput) =>
  apiClient.post<Assessment>(`${BASE}/assessments`, body);
export const updateAssessment = (id: string, body: AssessmentPatch) =>
  apiClient.patch<Assessment>(`${BASE}/assessments/${id}`, body);
export const deleteAssessment = (id: string) => apiClient.delete<void>(`${BASE}/assessments/${id}`);
export const bulkDeleteAssessments = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/assessments/bulk-delete`, { ids });

// ── Score sheet: one class subject, one term ──────────────────────────────────

export interface SheetColumn {
  id: string;
  name: string;
  type: Ref;
  component: Component;
  max_marks: number;
  date: string | null;
}

export interface ScoreCell {
  status: ScoreStatus;
  score: number | null;
  remark: string | null;
}

export interface SubjectResult {
  class_score: number | null;
  exam_score: number | null;
  total: number | null;
  grade: string | null;
  interpretation: string | null;
  points: number | null;
  position: number | null;
  /** Assessments without a score for this student. */
  missing: number;
}

export interface SheetStudent {
  id: string;
  student_number: string;
  full_name: string;
  /** False: has scores here but is no longer on the subject. Read-only. */
  in_class: boolean;
  /** assessment id → score; no key = not entered yet. */
  scores: Record<string, ScoreCell>;
  result: SubjectResult;
}

export interface Sheet {
  class_subject_id: string;
  school_class: Ref;
  subject: Ref;
  term: Ref;
  academic_year: Ref;
  teacher: Ref | null;
  is_elective: boolean;
  class_score_weight: number;
  exam_weight: number;
  scale: Ref | null;
  assessments: SheetColumn[];
  students: SheetStudent[];
  locked: boolean;
  can_edit: boolean;
  read_only_reason: string | null;
}

export interface ScoreInput {
  assessment_id: string;
  student_id: string;
  /** null clears the score (back to "not entered"). */
  status: ScoreStatus | null;
  score: number | null;
  remark?: string | null;
}

export interface SheetKey {
  class_subject_id: string;
  term_id: string;
}

export const getSheet = (k: SheetKey) => apiClient.get<Sheet>(`${BASE}/sheet${qs(k)}`);
export const saveSheet = (k: SheetKey, scores: ScoreInput[]) =>
  apiClient.put<Sheet>(`${BASE}/sheet${qs(k)}`, { scores });
export const exportSheet = (k: SheetKey) => apiClient.getBlob(`${BASE}/sheet/export${qs(k)}`);

export interface ImportRow {
  row_number: number;
  student_number: string;
  label: string;
  action: "update" | "unchanged" | "error";
  changes: string[];
  errors: string[];
}

export interface ImportOutcome {
  total_rows: number;
  updated: number;
  unchanged: number;
  error_count: number;
  file_errors: string[];
  rows: ImportRow[];
}

function fileForm(file: File): FormData {
  const form = new FormData();
  form.append("file", file);
  return form;
}

export const checkSheetImport = (k: SheetKey, file: File) =>
  apiClient.postForm<ImportOutcome>(`${BASE}/sheet/import/check${qs(k)}`, fileForm(file));
export const importSheet = (k: SheetKey, file: File) =>
  apiClient.postForm<ImportOutcome>(`${BASE}/sheet/import${qs(k)}`, fileForm(file));

// ── Results ───────────────────────────────────────────────────────────────────

export interface BroadsheetSubject {
  class_subject_id: string;
  subject: Ref;
  code: string;
  is_elective: boolean;
}

export interface BroadsheetStudent {
  id: string;
  student_number: string;
  full_name: string;
  /** class subject id → result; no key = doesn't take it. */
  subjects: Record<string, SubjectResult>;
  subjects_taken: number;
  total: number | null;
  average: number | null;
  position: number | null;
  aggregate: number | null;
  aggregate_note: string | null;
  subjects_passed: number;
  missing: number;
}

export interface Broadsheet {
  school_class: Ref;
  term: Ref;
  academic_year: Ref;
  grade_level: Ref;
  scale: Ref | null;
  show_aggregate: boolean;
  class_score_weight: number;
  exam_weight: number;
  pass_mark: number;
  subjects: BroadsheetSubject[];
  students: BroadsheetStudent[];
  missing_scores: number;
  /** Frozen figures of published reports, not live ones. */
  published: boolean;
  report_set_id: string | null;
}

export interface ClassTermKey {
  class_id: string;
  term_id: string;
}

export const getBroadsheet = (k: ClassTermKey) =>
  apiClient.get<Broadsheet>(`${BASE}/results/class${qs(k)}`);
export const broadsheetPdf = (k: ClassTermKey, inline = true) =>
  apiClient.getBlob(`${BASE}/results/class/pdf${qs({ ...k, inline })}`);
export const broadsheetXlsx = (k: ClassTermKey) =>
  apiClient.getBlob(`${BASE}/results/class/xlsx${qs(k)}`);

export interface StudentTermSubject {
  subject: Ref;
  result: SubjectResult;
}

export interface StudentTermResult {
  term: Ref;
  academic_year: Ref;
  school_class: Ref;
  report_set_id: string | null;
  report_id: string | null;
  report_status: ReportStatus | null;
  subjects: StudentTermSubject[];
  total: number | null;
  average: number | null;
  position: number | null;
  out_of: number;
  aggregate: number | null;
}

export interface StudentResults {
  student: Ref;
  student_number: string;
  academic_year: Ref | null;
  terms: StudentTermResult[];
}

export const getStudentResults = (p: { student_id: string; academic_year_id?: string }) =>
  apiClient.get<StudentResults>(`${BASE}/results/student${qs(p)}`);

// ── Term reports ──────────────────────────────────────────────────────────────

export interface ReportSetListItem {
  id: string;
  school_class: Ref;
  term: Ref;
  academic_year: Ref;
  status: ReportStatus;
  students: number;
  comments_written: number;
  published_at: string | null;
  published_by: Ref | null;
}

export interface StudentReportRow {
  id: string;
  student: Ref;
  student_number: string;
  in_class: boolean;
  total: number | null;
  average: number | null;
  position: number | null;
  aggregate: number | null;
  conduct: string | null;
  attitude: string | null;
  interest: string | null;
  class_teacher_comment: string | null;
  head_comment: string | null;
  emailed_at: string | null;
}

export interface ReportSet {
  id: string;
  school_class: Ref;
  term: Ref;
  academic_year: Ref;
  class_teacher: Ref | null;
  status: ReportStatus;
  published_at: string | null;
  published_by: Ref | null;
  next_term_begins: string | null;
  is_last_term: boolean;
  reports: StudentReportRow[];
  /** What stops publishing; empty = can publish. */
  publish_problems: string[];
  can_edit_comments: boolean;
  can_edit_head_comment: boolean;
  can_publish: boolean;
  emails_enabled: boolean;
}

export interface StudentReportPatch {
  conduct?: string | null;
  attitude?: string | null;
  interest?: string | null;
  class_teacher_comment?: string | null;
  head_comment?: string | null;
}

export interface FillResult {
  filled: number;
  no_template: number;
  report_set: ReportSet;
}

export interface EmailResult {
  queued: number;
  no_address: number;
}

export interface ReportSetListParams {
  q?: string;
  academic_year_id?: string;
  term_id?: string;
  class_id?: string;
  status?: ReportStatus;
  sort?: string;
  page?: number;
  size?: number;
}

export const listReportSets = (p: ReportSetListParams = {}) =>
  apiClient.get<Page<ReportSetListItem>>(`${BASE}/report-sets${qs(p)}`);
export const createReportSet = (body: ClassTermKey) =>
  apiClient.post<ReportSet>(`${BASE}/report-sets`, body);
export const bulkCreateReportSets = (termId: string) =>
  apiClient.post<{ created: number }>(`${BASE}/report-sets/bulk-create`, { term_id: termId });
export const bulkDeleteReportSets = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/report-sets/bulk-delete`, { ids });
export const getReportSet = (id: string) => apiClient.get<ReportSet>(`${BASE}/report-sets/${id}`);
export const deleteReportSet = (id: string) => apiClient.delete<void>(`${BASE}/report-sets/${id}`);
export const updateStudentReport = (setId: string, reportId: string, body: StudentReportPatch) =>
  apiClient.patch<StudentReportRow>(`${BASE}/report-sets/${setId}/reports/${reportId}`, body);
export const fillComments = (setId: string, kind: CommentKind, overwrite = false) =>
  apiClient.post<FillResult>(`${BASE}/report-sets/${setId}/fill-comments`, { kind, overwrite });
export const publishReportSet = (id: string) =>
  apiClient.post<ReportSet>(`${BASE}/report-sets/${id}/publish`, {});
export const reopenReportSet = (id: string, reason: string) =>
  apiClient.post<ReportSet>(`${BASE}/report-sets/${id}/reopen`, { reason });
export const emailReportCards = (id: string) =>
  apiClient.post<EmailResult>(`${BASE}/report-sets/${id}/email`, {});
export const reportSetPdf = (id: string, inline = true) =>
  apiClient.getBlob(`${BASE}/report-sets/${id}/pdf${qs({ inline })}`);
export const studentReportPdf = (setId: string, reportId: string, inline = true) =>
  apiClient.getBlob(`${BASE}/report-sets/${setId}/reports/${reportId}/pdf${qs({ inline })}`);

// ── Dashboard ─────────────────────────────────────────────────────────────────

export interface DashboardClass {
  school_class: Ref;
  grade_level: Ref;
  subjects: number;
  assessments: number;
  scores_entered: number;
  scores_expected: number;
  report_set_id: string | null;
  report_status: ReportStatus | null;
}

export interface DashboardSubject {
  class_subject_id: string;
  name: string;
  assessments: number;
  scores_entered: number;
  scores_expected: number;
  locked: boolean;
}

export interface ExamsDashboard {
  term: Ref | null;
  academic_year: Ref | null;
  term_start: string | null;
  term_end: string | null;
  classes: DashboardClass[];
  my_subjects: DashboardSubject[];
  reports_published: number;
  reports_total: number;
}

export const getDashboard = (termId?: string) =>
  apiClient.get<ExamsDashboard>(`${BASE}/dashboard${qs({ term_id: termId })}`);

/** Entered of expected as a whole percentage (0 when nothing is expected). */
export function progressPercent(entered: number, expected: number): number {
  if (!expected) return 0;
  return Math.min(100, Math.round((entered / expected) * 100));
}

// ── Added by the score sheet / term reports screens ───────────────────────────

/** Badge tone of a report set's status (lists, the dashboard, the set page). */
export const REPORT_STATUS_TONE: Record<ReportStatus, "neutral" | "good"> = {
  draft: "neutral",
  published: "good",
};

// ── Exam timetables (Phase 12) ────────────────────────────────────────────────

export const TIMETABLE_MAX_LEN = {
  name: 100,
  notes: 500,
  paper: 64,
  sittingNotes: 255,
  title: 200,
  message: 5000,
  reason: 500,
} as const;

export type TimetableStatus = "draft" | "published";
export const TIMETABLE_STATUS_LABELS: Record<TimetableStatus, string> = {
  draft: "Draft",
  published: "Published",
};

/** What a timetable PDF is arranged by. */
export type TimetablePdfBy = "overview" | "class" | "room" | "invigilator";
export const TIMETABLE_PDF_LABELS: Record<TimetablePdfBy, string> = {
  overview: "Whole timetable",
  class: "By class",
  room: "By room",
  invigilator: "By invigilator",
};

export const TIMETABLE_RES_MODEL = "exm_timetables";

export interface ExamTimetableListItem {
  id: string;
  name: string;
  term: Ref;
  academic_year: Ref;
  start_date: string;
  end_date: string;
  status: TimetableStatus;
  assessment_type: Ref | null;
  sittings: number;
  classes: number;
  /** Published, then changed: the invigilators' calendars are behind. */
  needs_publish: boolean;
  published_at: string | null;
  created_at: string;
  updated_at: string | null;
}

export interface RoomRef {
  id: string;
  name: string;
  seats: number | null;
}

export interface SittingClass {
  school_class: Ref;
  class_subject_id: string;
  assessment: Ref | null;
  room: RoomRef | null;
  /** The students who write it (an elective's takers only). */
  students: number;
}

export interface SittingInvigilator {
  teacher: Ref;
  /** Null: across the sitting. */
  room: RoomRef | null;
  has_user: boolean;
}

export interface SittingRoom {
  room: RoomRef;
  classes: string[];
  students: number;
  invigilators: string[];
}

export interface Sitting {
  id: string;
  subject: Ref;
  paper: string | null;
  /** "Mathematics Paper 2" */
  label: string;
  date: string;
  /** "HH:MM" */
  start_time: string;
  end_time: string;
  notes: string | null;
  classes: SittingClass[];
  invigilators: SittingInvigilator[];
  rooms: SittingRoom[];
  warnings: string[];
}

export interface ExamTimetable extends ExamTimetableListItem {
  notes: string | null;
  published_by: string | null;
  sitting_list: Sitting[];
  warnings: number;
  can_schedule: boolean;
  /** The Portal is on: publishing can tell families. */
  portal_on: boolean;
}

export interface ExamTimetableInput {
  term_id: string;
  name: string;
  start_date: string;
  end_date: string;
  assessment_type_id: string | null;
  notes: string | null;
}

export interface SittingInput {
  subject_id: string;
  paper: string | null;
  date: string;
  start_time: string;
  end_time: string;
  notes: string | null;
  classes: { class_id: string; assessment_id: string | null; room_id: string | null }[];
  invigilators: { teacher_id: string; room_id: string | null }[];
}

export interface SittingClassOption {
  class_id: string;
  class_name: string;
  grade_level: string | null;
  class_subject_id: string;
  is_elective: boolean;
  students: number;
  home_room_id: string | null;
  assessments: { id: string; name: string; type: Ref }[];
  /** Linked on save when none is picked. */
  default_assessment_id: string | null;
}

export interface PublishInput {
  announce: boolean;
  title?: string | null;
  message?: string | null;
}

export interface PublishOutcome {
  timetable: ExamTimetable;
  sittings: number;
  events_created: number;
  invigilators: number;
  skipped: { teacher: string; reason: string }[];
  announcement_id: string | null;
  announcement_note: string | null;
}

export interface AssessmentsCreated {
  created: number;
  linked: number;
  skipped: string[];
}

export interface ExamTimetableListParams {
  q?: string;
  term_id?: string;
  academic_year_id?: string;
  status?: TimetableStatus;
  sort?: string;
  page?: number;
  size?: number;
}

const TT = `${BASE}/exam-timetables`;

export const fetchExamTimetables = (p: ExamTimetableListParams) =>
  apiClient.get<Page<ExamTimetableListItem>>(`${TT}${qs(p)}`);
export const fetchExamTimetable = (id: string) => apiClient.get<ExamTimetable>(`${TT}/${id}`);
export const createExamTimetable = (body: ExamTimetableInput) =>
  apiClient.post<ExamTimetable>(TT, body);
export const updateExamTimetable = (id: string, body: Partial<Omit<ExamTimetableInput, "term_id">>) =>
  apiClient.patch<ExamTimetable>(`${TT}/${id}`, body);
export const deleteExamTimetable = (id: string) => apiClient.delete<void>(`${TT}/${id}`);
export const bulkDeleteExamTimetables = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${TT}/bulk-delete`, { ids });
export const fetchSittingClassOptions = (id: string, subjectId: string) =>
  apiClient.get<SittingClassOption[]>(`${TT}/${id}/class-options${qs({ subject_id: subjectId })}`);
export const addSitting = (id: string, body: SittingInput) =>
  apiClient.post<Sitting>(`${TT}/${id}/sittings`, body);
export const updateSitting = (id: string, sittingId: string, body: SittingInput) =>
  apiClient.put<Sitting>(`${TT}/${id}/sittings/${sittingId}`, body);
export const deleteSitting = (id: string, sittingId: string) =>
  apiClient.delete<void>(`${TT}/${id}/sittings/${sittingId}`);
export const createMissingAssessments = (id: string) =>
  apiClient.post<AssessmentsCreated>(`${TT}/${id}/create-assessments`, {});
export const publishExamTimetable = (id: string, body: PublishInput) =>
  apiClient.post<PublishOutcome>(`${TT}/${id}/publish`, body);
export const examTimetableToDraft = (id: string, reason: string) =>
  apiClient.post<ExamTimetable>(`${TT}/${id}/to-draft`, { reason });
export const examTimetablePdf = (id: string, by: TimetablePdfBy, inline = true) =>
  apiClient.getBlob(`${TT}/${id}/pdf${qs({ by, inline })}`);

/** "Mon 16 Mar" style date with the time span, for a sitting's heading. */
export function sittingTimes(s: Pick<Sitting, "start_time" | "end_time">): string {
  return `${s.start_time}–${s.end_time}`;
}
