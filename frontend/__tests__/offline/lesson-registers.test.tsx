/**
 * Lesson registers on the device: the Registers page lists the day's lessons
 * when the school takes registers by lesson (or both ways), and a lesson's
 * register is taken on `/offline/registers/lesson?class=&period=&date=`.
 *
 * jsdom has no IndexedDB or WebCrypto, so the device's bundles and queue
 * are mocked at the hooks that read them.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import OfflineRegistersPage from "@/app/(dashboard)/offline/registers/page";
import OfflineTakeLessonPage from "@/app/(dashboard)/offline/registers/lesson/page";
import OfflineTakeRegisterPage from "@/app/(dashboard)/offline/registers/take/page";
import { KIND_LABELS, entryHref, entryTitle } from "@/components/offline/home/format";
import type { OutboxSummary } from "@/lib/offline/outbox";
import type { AttendanceBundle, OfflineLesson, OfflineStudent, SchoolBundle } from "@/lib/offline/types";

const mockSearchParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/offline/registers"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
  }),
}));

jest.mock("@/components/offline/OfflineGate", () => ({
  OfflineGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

jest.mock("@/lib/offline/roster", () => ({
  ...jest.requireActual("@/lib/offline/roster"),
  todayIn: () => "2026-01-14",
}));

type Loaded = { data: unknown; loading: boolean; error: string | null };
const mockBundles: Record<string, Loaded> = {};
let mockEntry: Loaded = { data: null, loading: false, error: null };
jest.mock("@/lib/offline/use-bundle", () => ({
  useOfflineBundle: (name: string) => mockBundles[name],
  useOutboxEntry: () => mockEntry,
}));

let mockOutbox: Record<string, unknown>[] = [];
jest.mock("@/lib/offline/use-offline", () => ({
  useOfflineState: () => ({ ready: true, supported: true, unlocked: true, outbox: mockOutbox }),
}));

jest.mock("@/lib/offline/outbox", () => ({
  ...jest.requireActual("@/lib/offline/outbox"),
  saveLessonRegister: jest.fn(() => Promise.resolve({})),
  saveRegister: jest.fn(() => Promise.resolve({})),
}));

jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

import { saveLessonRegister, saveRegister } from "@/lib/offline/outbox";

const saveLesson = saveLessonRegister as jest.Mock;

function student(id: string, first: string, last: string): OfflineStudent {
  return {
    id,
    student_number: `STU-${id.toUpperCase()}`,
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
    weekday: 2,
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

const SCHOOL: SchoolBundle = {
  generated_at: "2026-01-14T08:00:00Z",
  today: DAY,
  time_zone: "Africa/Accra",
  scope: "all",
  year: { id: "y", name: "2025/26", start_date: "2025-09-01", end_date: "2026-07-31" },
  terms: [{ id: "t2", name: "Term 2", start_date: "2026-01-05", end_date: "2026-04-01" }],
  school_days: [0, 1, 2, 3, 4],
  closures: [],
  periods: [
    { id: "p1", name: "Period 1", sequence: 1, start_time: "08:40:00", end_time: "09:20:00", is_break: false },
    { id: "p2", name: "Period 2", sequence: 2, start_time: "09:20:00", end_time: "10:00:00", is_break: false },
  ],
  classes: [
    { id: "a", name: "Basic 7A", grade_level: "Basic 7", class_teacher: null, room: null, mine: true },
    { id: "b", name: "Basic 7B", grade_level: "Basic 7", class_teacher: null, room: null, mine: false },
  ],
  enrollments: [
    { class_id: "a", student_id: "kofi", enrolled_on: "2025-09-01", ended_on: null },
    { class_id: "a", student_id: "ama", enrolled_on: "2025-09-01", ended_on: null },
    { class_id: "b", student_id: "esi", enrolled_on: "2025-09-01", ended_on: null },
  ],
  students: [student("kofi", "Kofi", "Mensah"), student("ama", "Ama", "Owusu"), student("esi", "Esi", "Adjei")],
  timetable: [
    slot({}),
    slot({ period_id: "p2", subject: "French", class_subject_id: "cs-fr", teacher: "Efua Owusu", teacher_id: "tch-efua", is_elective: true }),
    slot({ class_id: "b", period_id: "p1", subject: "Science", class_subject_id: "cs-sci", teacher: "Yaw Boateng", teacher_id: "tch-yaw" }),
  ],
  electives: [{ class_subject_id: "cs-fr", student_id: "ama" }],
};

function attendance(overrides: Partial<AttendanceBundle> = {}): AttendanceBundle {
  return {
    generated_at: "2026-01-14T08:00:00Z",
    today: DAY,
    days_back: 14,
    days_ahead: 14,
    can_create: true,
    can_update: true,
    class_ids: ["a", "b"],
    registers: [],
    mode: "lesson",
    any_lesson: false,
    teacher_ids: ["tch-kwame"],
    lesson_registers: [
      {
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
        lines: [
          { student_id: "kofi", status: "present", minutes_late: null, reason: null },
          { student_id: "ama", status: "absent", minutes_late: null, reason: null },
        ],
      },
    ],
    ...overrides,
  };
}

function serve(att: AttendanceBundle = attendance(), school: SchoolBundle = SCHOOL) {
  mockBundles.school = { data: school, loading: false, error: null };
  mockBundles.attendance = { data: att, loading: false, error: null };
}

const lessonRow = (cls: string, period: string) => within(screen.getByTestId(`lesson-${cls}-${period}`));

beforeEach(() => {
  mockOutbox = [];
  mockEntry = { data: null, loading: false, error: null };
  saveLesson.mockClear();
  (saveRegister as jest.Mock).mockClear();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  serve();
});

describe("the Registers page", () => {
  it("lists no lessons when the school takes the register once a day", () => {
    serve(attendance({ mode: "daily" }));
    render(<OfflineRegistersPage />);
    expect(screen.queryByTestId("lessons")).not.toBeInTheDocument();
    expect(screen.getByTestId("class-a")).toBeInTheDocument();
  });

  it("by lesson, lists the person's own lessons first, with the day register read-only", () => {
    render(<OfflineRegistersPage />);
    expect(screen.getByTestId("by-lesson")).toHaveTextContent(
      "This school takes attendance by lesson: the day's register comes from each student's first lesson of the day.",
    );
    // The day register can be looked at, not taken.
    const dayLink = within(screen.getByTestId("class-b")).getByRole("link", {
      name: "View the register of Basic 7B",
    });
    expect(dayLink).toHaveAttribute("title", expect.stringContaining("takes attendance by lesson"));

    const section = within(screen.getByTestId("lessons"));
    expect(section.getByText("Lessons (1)")).toBeInTheDocument();
    expect(section.getByLabelText("Only my lessons")).toBeChecked();
    expect(lessonRow("a", "p1").getByText("Period 1")).toBeInTheDocument();
    expect(lessonRow("a", "p1").getByText("08:40–09:20")).toBeInTheDocument();
    expect(lessonRow("a", "p1").getByText("Taken")).toBeInTheDocument();
    expect(lessonRow("a", "p1").getByText(/1 present, 1 absent, 0 late, 0 excused/)).toBeInTheDocument();
    expect(
      lessonRow("a", "p1").getByRole("link", { name: "Correct the register of Mathematics, Period 1 in Basic 7A" }),
    ).toHaveAttribute("href", "/offline/registers/lesson?class=a&period=p1&date=2026-01-14");
  });

  it("shows every lesson when asked, others' read-only with the reason", () => {
    mockSearchParams.set("lessons", "all");
    mockOutbox = [
      {
        id: "lesson:b:2026-01-14:p1",
        kind: "lesson",
        state: "conflict",
        classId: "b",
        className: "Basic 7B",
        date: DAY,
        periodId: "p1",
        periodName: "Period 1",
        subject: "Science",
        updatedAt: "2026-01-14T09:00:00Z",
      },
    ];
    render(<OfflineRegistersPage />);
    const section = within(screen.getByTestId("lessons"));
    expect(section.getByText("Lessons (3)")).toBeInTheDocument();
    expect(section.getByText(/You can only take the register of the lessons you teach\./)).toBeInTheDocument();

    const french = lessonRow("a", "p2");
    expect(french.getByText("Elective")).toBeInTheDocument();
    expect(french.getByText("Not taken")).toBeInTheDocument();
    expect(french.getByRole("link", { name: "View the register of French, Period 2 in Basic 7A" })).toHaveAttribute(
      "title",
      "You can only take the register of the lessons you teach.",
    );
    // A lesson saved on this device and sent back.
    expect(lessonRow("b", "p1").getByText("Needs attention")).toBeInTheDocument();
    expect(
      lessonRow("b", "p1").getByRole("link", { name: "Settle the register of Science, Period 1 in Basic 7B" }),
    ).toBeInTheDocument();
    // Periods in order, then classes.
    expect(screen.getAllByTestId(/^lesson-/).map((r) => r.dataset.testid)).toEqual([
      "lesson-a-p1",
      "lesson-b-p1",
      "lesson-a-p2",
    ]);
  });

  it("a manager may take any lesson; both ways, the day register is taken too", () => {
    serve(attendance({ mode: "both", any_lesson: true, teacher_ids: [] }));
    render(<OfflineRegistersPage />);
    expect(screen.queryByTestId("by-lesson")).not.toBeInTheDocument();
    expect(
      within(screen.getByTestId("class-b")).getByRole("link", { name: "Take the register of Basic 7B" }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Only my lessons")).not.toBeInTheDocument();
    expect(
      lessonRow("a", "p2").getByRole("link", { name: "Take the register of French, Period 2 in Basic 7A" }),
    ).toBeInTheDocument();
    expect(
      lessonRow("b", "p1").getByRole("link", { name: "Take the register of Science, Period 1 in Basic 7B" }),
    ).toBeInTheDocument();
  });

  it("narrows the lessons to one class", () => {
    serve(attendance({ any_lesson: true }));
    mockSearchParams.set("lessons", "all");
    mockSearchParams.set("class", "b");
    render(<OfflineRegistersPage />);
    expect(screen.getAllByTestId(/^lesson-/).map((r) => r.dataset.testid)).toEqual(["lesson-b-p1"]);
  });

  it("lists lesson registers saved on this device for other days", () => {
    mockOutbox = [
      {
        id: "lesson:a:2026-01-13:p2",
        kind: "lesson",
        state: "pending",
        classId: "a",
        className: "Basic 7A",
        date: "2026-01-13",
        periodId: "p2",
        periodName: "Period 2",
        subject: "French",
        updatedAt: "2026-01-13T09:00:00Z",
      },
    ];
    render(<OfflineRegistersPage />);
    const section = screen.getByRole("heading", { name: "Saved on this device for other days (1)" }).parentElement!;
    expect(within(section).getByText("French, Period 2")).toBeInTheDocument();
    expect(
      within(section).getByRole("link", { name: /Open the register of French, Period 2 in Basic 7A/ }),
    ).toHaveAttribute("href", "/offline/registers/lesson?class=a&period=p2&date=2026-01-13");
  });
});

describe("taking a lesson's register", () => {
  function open(cls: string, period: string) {
    mockSearchParams.set("class", cls);
    mockSearchParams.set("period", period);
    mockSearchParams.set("date", DAY);
    return render(<OfflineTakeLessonPage />);
  }

  it("lists only the students who take an elective, and keeps it as a lesson register", async () => {
    serve(attendance({ teacher_ids: ["tch-efua"] }));
    open("a", "p2");
    expect(screen.getByText("Period 2")).toBeInTheDocument();
    expect(screen.getByText("Elective")).toBeInTheDocument();
    expect(screen.getByText("Ama Owusu")).toBeInTheDocument();
    expect(screen.queryByText("Kofi Mensah")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save on this device" }));
    await waitFor(() => expect(saveLesson).toHaveBeenCalled());
    expect(saveLesson).toHaveBeenCalledWith({
      classId: "a",
      className: "Basic 7A",
      date: DAY,
      lines: [{ student_id: "ama", status: "present", minutes_late: null, reason: null }],
      notes: null,
      baseExists: false,
      baseUpdatedAt: null,
      periodId: "p2",
      periodName: "Period 2",
      classSubjectId: "cs-fr",
      subject: "French",
    });
    expect(saveRegister).not.toHaveBeenCalled();
  });

  it("is read-only, with the reason, for a lesson the person doesn't teach", () => {
    open("b", "p1");
    expect(screen.getByTestId("not-allowed")).toHaveTextContent(
      "You can only take the register of the lessons you teach.",
    );
    expect(screen.getByRole("button", { name: "Save on this device" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save on this device" })).toHaveAttribute(
      "title",
      "You can only take the register of the lessons you teach.",
    );
  });

  it("starts from the downloaded register when correcting one", () => {
    open("a", "p1");
    expect(screen.getByText(/Taken by Kwame Asante/)).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save on this device" });
    expect(save).toBeDisabled();
    expect(save).toHaveAttribute("title", "Nothing has changed yet");
  });

  it("can't be taken in daily mode", () => {
    serve(attendance({ mode: "daily" }));
    open("a", "p1");
    expect(screen.getByTestId("day-problem")).toHaveTextContent("This school takes the register once a day.");
  });

  it("says so when the class has no such lesson", () => {
    open("a", "nope");
    expect(screen.getByText("This lesson isn't on this device")).toBeInTheDocument();
  });

  it("settles a lesson register somebody else saved first", () => {
    mockEntry = {
      data: {
        summary: {
          id: "lesson:a:2026-01-14:p1",
          kind: "lesson",
          state: "conflict",
          classId: "a",
          className: "Basic 7A",
          date: DAY,
          updatedAt: "2026-01-14T10:00:00Z",
        },
        change: {
          classId: "a",
          className: "Basic 7A",
          date: DAY,
          periodId: "p1",
          periodName: "Period 1",
          classSubjectId: "cs-math",
          subject: "Mathematics",
          lines: [
            { student_id: "kofi", status: "absent", minutes_late: null, reason: null },
            { student_id: "ama", status: "absent", minutes_late: null, reason: null },
          ],
          notes: null,
          baseExists: false,
          baseUpdatedAt: null,
          recordedAt: "2026-01-14T09:00:00Z",
          problem: "Kwame Asante has already taken the register.",
          server: {
            id: "lr1",
            exists: true,
            class_id: "a",
            date: DAY,
            notes: null,
            taken_by: { id: "u2", name: "Kwame Asante" },
            taken_at: "2026-01-14T09:00:00Z",
            updated_at: "2026-01-14T09:30:00Z",
            lines: [
              { student_id: "kofi", student_number: "STU-KOFI", full_name: "Kofi Mensah", status: "present", minutes_late: null, reason: null, in_class: true, recorded: true },
              { student_id: "ama", student_number: "STU-AMA", full_name: "Ama Owusu", status: "absent", minutes_late: null, reason: null, in_class: true, recorded: true },
            ],
          },
        },
      },
      loading: false,
      error: null,
    };
    open("a", "p1");
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Changed by someone else");
    expect(alert).toHaveTextContent("1 of 2 students differ");
    expect(screen.getByRole("button", { name: "Send with these marks" })).toBeEnabled();
  });
});

describe("the day's register by lesson", () => {
  it("can't be taken by hand, and says why", () => {
    mockSearchParams.set("class", "a");
    mockSearchParams.set("date", DAY);
    render(<OfflineTakeRegisterPage />);
    expect(screen.getByTestId("day-problem")).toHaveTextContent(
      "This school takes attendance by lesson: the day's register comes from each student's first lesson of the day.",
    );
    expect(screen.getByRole("button", { name: "Save on this device" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "This class's lessons" })).toHaveAttribute(
      "href",
      "/offline/registers?date=2026-01-14&class=a",
    );
  });
});

it("names and links a queued lesson register on the Offline home", () => {
  const entry = {
    id: "lesson:a:2026-01-14:p2",
    kind: "lesson",
    state: "pending",
    userId: "u1",
    classId: "a",
    className: "Basic 7A",
    date: DAY,
    classSubjectId: "cs-fr",
    termId: null,
    subject: "French",
    termName: null,
    periodId: "p2",
    periodName: "Period 2",
    createdAt: "2026-01-14T09:00:00Z",
    updatedAt: "2026-01-14T09:00:00Z",
    attempts: 0,
  } satisfies OutboxSummary;
  expect(KIND_LABELS.lesson).toBe("Lesson register");
  expect(entryTitle(entry, (d) => d)).toBe("Basic 7A · French, Period 2 · 2026-01-14");
  expect(entryHref(entry)).toBe("/offline/registers/lesson?class=a&period=p2&date=2026-01-14");
});
