/**
 * @jest-environment node
 *
 * The lesson rules worked out on the device (`lib/offline/roster.ts`), which
 * mirror `attendance/services/lessons.py`: a class's lessons on a day, the
 * lesson's teacher, who is on an elective's register, and who may take it.
 */
import {
  DAILY_MODE,
  NOT_ON_TIMETABLE,
  NO_TEACHER,
  ONLY_OWN_LESSONS,
  attendanceMode,
  findLesson,
  isMyLesson,
  lessonNotMine,
  lessonProblem,
  lessonRoster,
  lessonsOn,
} from "@/lib/offline/roster";
import type { AttendanceBundle, OfflineLesson, OfflineStudent, SchoolBundle } from "@/lib/offline/types";

function student(id: string, first: string, last: string): OfflineStudent {
  return {
    id,
    student_number: id.toUpperCase(),
    first_name: first,
    last_name: last,
    full_name: `${first} ${last}`,
    gender: null,
    date_of_birth: null,
    status: "active",
    phone: null,
    email: null,
    address: null,
    medical_notes: null,
    guardians: [],
  };
}

function slot(overrides: Partial<OfflineLesson>): OfflineLesson {
  return {
    class_id: "a",
    term_id: "t2",
    weekday: 2, // Wednesday
    period_id: "p1",
    subject: "Mathematics",
    teacher: "Kwame Asante",
    room: null,
    class_subject_id: "cs-math",
    teacher_id: "tch-kwame",
    is_elective: false,
    ...overrides,
  };
}

// 2026-01-14 is a Wednesday in Term 2.
const DAY = "2026-01-14";
const TODAY = "2026-01-15";

const SCHOOL: SchoolBundle = {
  generated_at: "2026-01-15T08:00:00Z",
  today: TODAY,
  time_zone: "Africa/Accra",
  scope: "all",
  year: { id: "y", name: "2025/26", start_date: "2025-09-01", end_date: "2026-07-31" },
  terms: [
    { id: "t1", name: "Term 1", start_date: "2025-09-01", end_date: "2025-12-15" },
    { id: "t2", name: "Term 2", start_date: "2026-01-05", end_date: "2026-04-01" },
  ],
  school_days: [0, 1, 2, 3, 4],
  closures: [{ name: "Founders' Day", start_date: "2026-01-07", end_date: "2026-01-07" }],
  periods: [
    { id: "p2", name: "Period 2", sequence: 2, start_time: "09:20:00", end_time: "10:00:00", is_break: false },
    { id: "p1", name: "Period 1", sequence: 1, start_time: "08:40:00", end_time: "09:20:00", is_break: false },
    { id: "brk", name: "Break", sequence: 3, start_time: "10:00:00", end_time: "10:30:00", is_break: true },
    { id: "p4", name: "Period 4", sequence: 4, start_time: "10:30:00", end_time: "11:10:00", is_break: false },
  ],
  classes: [{ id: "a", name: "Basic 7A", grade_level: "Basic 7", class_teacher: null, room: "Block A1", mine: true }],
  enrollments: [
    { class_id: "a", student_id: "kofi", enrolled_on: "2025-09-01", ended_on: null },
    { class_id: "a", student_id: "ama", enrolled_on: "2025-09-01", ended_on: null },
    // Left on 13 Jan: not on any register from that day.
    { class_id: "a", student_id: "esi", enrolled_on: "2025-09-01", ended_on: "2026-01-13" },
  ],
  students: [student("kofi", "Kofi", "Mensah"), student("ama", "Ama", "Owusu"), student("esi", "Esi", "Adjei")],
  timetable: [
    slot({ period_id: "p2", subject: "French", class_subject_id: "cs-fr", teacher_id: "tch-efua", teacher: null, is_elective: true, room: "Lab" }),
    slot({ period_id: "p1" }),
    // A break period, another weekday, another term, another class: not lessons that day.
    slot({ period_id: "brk", subject: "Assembly", class_subject_id: "cs-x" }),
    slot({ period_id: "p4", weekday: 3 }),
    slot({ period_id: "p4", term_id: "t1" }),
    slot({ period_id: "p4", class_id: "b" }),
  ],
  electives: [
    { class_subject_id: "cs-fr", student_id: "ama" },
    { class_subject_id: "cs-fr", student_id: "esi" },
  ],
};

function attendance(overrides: Partial<AttendanceBundle> = {}): AttendanceBundle {
  return {
    generated_at: "2026-01-15T08:00:00Z",
    today: TODAY,
    days_back: 14,
    days_ahead: 14,
    can_create: true,
    can_update: true,
    class_ids: ["a"],
    registers: [],
    mode: "lesson",
    any_lesson: false,
    teacher_ids: ["tch-kwame"],
    lesson_registers: [],
    ...overrides,
  };
}

const lessonRegister = (overrides: Record<string, unknown> = {}) => ({
  id: "lr1",
  class_id: "a",
  date: DAY,
  period_id: "p1",
  class_subject_id: "cs-math",
  subject: "Mathematics",
  teacher_id: "tch-kwame",
  updated_at: "2026-01-14T09:00:00Z",
  notes: null,
  taken_by: "Kwame Asante",
  taken_at: "2026-01-14T09:00:00Z",
  lines: [],
  ...overrides,
});

describe("a class's lessons on a day", () => {
  it("are its slots for the term and weekday in periods that aren't breaks, by period", () => {
    const lessons = lessonsOn(SCHOOL, attendance(), "a", DAY, TODAY);
    expect(lessons.map((l) => [l.periodId, l.subject])).toEqual([
      ["p1", "Mathematics"],
      ["p2", "French"],
    ]);
    expect(lessons[0]).toMatchObject({
      classSubjectId: "cs-math",
      teacherId: "tch-kwame",
      teacher: "Kwame Asante",
      room: "Block A1", // the class's room when the slot has none
      isElective: false,
      onTimetable: true,
      register: null,
    });
    expect(lessons[1]).toMatchObject({ isElective: true, room: "Lab", teacherId: "tch-efua" });
  });

  it("are none on a day no register can be taken, as on the server", () => {
    expect(lessonsOn(SCHOOL, attendance(), "a", "2026-01-07", TODAY)).toEqual([]); // closure
    expect(lessonsOn(SCHOOL, attendance(), "a", "2026-01-10", TODAY)).toEqual([]); // Saturday
    expect(lessonsOn(SCHOOL, attendance(), "a", "2026-01-21", TODAY)).toEqual([]); // future
  });

  it("carry the register taken for them, and keep one whose lesson left the timetable", () => {
    const att = attendance({
      lesson_registers: [
        lessonRegister(),
        lessonRegister({ id: "lr4", period_id: "p4", class_subject_id: "cs-hist", subject: "History", teacher_id: "tch-yaw" }),
      ],
    });
    const lessons = lessonsOn(SCHOOL, att, "a", DAY, TODAY);
    expect(lessons.map((l) => l.periodId)).toEqual(["p1", "p2", "p4"]);
    expect(lessons[0].register?.id).toBe("lr1");
    expect(lessons[2]).toMatchObject({
      subject: "History",
      teacherId: "tch-yaw",
      onTimetable: false,
      register: expect.objectContaining({ id: "lr4" }),
    });
  });

  it("keep the register's own subject and teacher when the timetable changed since", () => {
    const att = attendance({
      lesson_registers: [lessonRegister({ class_subject_id: "cs-sci", subject: "Science", teacher_id: "tch-yaw" })],
    });
    const lesson = findLesson(SCHOOL, att, "a", DAY, "p1");
    expect(lesson).toMatchObject({ subject: "Science", teacherId: "tch-yaw", onTimetable: true });
  });

  it("find one lesson by period, or nothing", () => {
    expect(findLesson(SCHOOL, attendance(), "a", DAY, "p2")?.subject).toBe("French");
    expect(findLesson(SCHOOL, attendance(), "a", DAY, "brk")).toBeNull();
    expect(findLesson(SCHOOL, attendance(), "a", DAY, "p4")).toBeNull();
  });
});

describe("who is on a lesson's register", () => {
  it("is the class that day for a core subject", () => {
    const math = findLesson(SCHOOL, attendance(), "a", DAY, "p1")!;
    expect(lessonRoster(SCHOOL, "a", DAY, math).map((s) => s.id)).toEqual(["kofi", "ama"]);
  });

  it("is only who takes it for an elective, among the class that day", () => {
    const french = findLesson(SCHOOL, attendance(), "a", DAY, "p2")!;
    // Esi takes French but left the class on 13 Jan.
    expect(lessonRoster(SCHOOL, "a", DAY, french).map((s) => s.id)).toEqual(["ama"]);
    expect(lessonRoster(SCHOOL, "a", "2026-01-12", french).map((s) => s.id)).toEqual(["esi", "ama"]);
  });

  it("is nobody for an elective nobody takes, and says so", () => {
    const school = { ...SCHOOL, electives: [] };
    const french = findLesson(school, attendance(), "a", DAY, "p2")!;
    expect(lessonRoster(school, "a", DAY, french)).toEqual([]);
    expect(lessonProblem(attendance(), french, "Basic 7A", 0)).toBe(
      "Nobody in Basic 7A takes French on 14 Jan 2026.",
    );
  });
});

describe("who may take it", () => {
  it("the lesson's teacher, or anyone who may take any lesson", () => {
    expect(lessonNotMine(attendance(), "tch-kwame")).toBeNull();
    expect(lessonNotMine(attendance(), "tch-efua")).toBe(ONLY_OWN_LESSONS);
    expect(lessonNotMine(attendance(), null)).toBe(NO_TEACHER);
    expect(lessonNotMine(attendance({ any_lesson: true }), "tch-efua")).toBeNull();
    expect(lessonNotMine(attendance({ any_lesson: true }), null)).toBeNull();
    expect(isMyLesson(attendance(), "tch-kwame")).toBe(true);
    expect(isMyLesson(attendance(), null)).toBe(false);
  });

  it("not in daily mode, nor for a lesson neither on the timetable nor taken", () => {
    const math = findLesson(SCHOOL, attendance(), "a", DAY, "p1")!;
    expect(lessonProblem(attendance(), math, "Basic 7A", 2)).toBeNull();
    expect(lessonProblem(attendance({ mode: "daily" }), math, "Basic 7A", 2)).toBe(DAILY_MODE);
    expect(lessonProblem(attendance(), { ...math, onTimetable: false }, "Basic 7A", 2)).toBe(NOT_ON_TIMETABLE);
  });
});

it("reads a download from before lesson registers as daily, with no lessons", () => {
  const old: AttendanceBundle = {
    generated_at: "2026-01-15T08:00:00Z",
    today: TODAY,
    days_back: 14,
    days_ahead: 14,
    can_create: true,
    can_update: true,
    class_ids: ["a"],
    registers: [],
  };
  expect(attendanceMode(old)).toBe("daily");
  expect(lessonNotMine(old, "tch-kwame")).toBe(ONLY_OWN_LESSONS);
  // A school download without the lesson fields lists no lessons it can't name.
  const school = { ...SCHOOL, timetable: SCHOOL.timetable.map((s) => ({ ...s, class_subject_id: undefined })), electives: undefined };
  expect(lessonsOn(school, old, "a", DAY, TODAY)).toEqual([]);
});
