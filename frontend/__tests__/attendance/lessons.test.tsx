/**
 * Attendance by lesson (Phase 13): the settings page, the day's lessons, a
 * lesson's register (who may take it, how it is sent), the lesson register
 * list, the board's lessons tile and the day register in "by lesson" mode.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AttendanceSettingsContent } from "@/components/attendance/AttendanceSettingsContent";
import { AttendanceToday } from "@/components/attendance/AttendanceToday";
import { LessonRegisterListContent } from "@/components/attendance/LessonRegisterListContent";
import { LessonsDayContent } from "@/components/attendance/LessonsDayContent";
import { TakeLessonContent } from "@/components/attendance/TakeLessonContent";
import { TakeRegisterContent, savedMessage } from "@/components/attendance/TakeRegisterContent";
import type { DayLesson, LessonDay, LessonSheet, Sheet } from "@/lib/attendance";

let mockSearchParams = new URLSearchParams();
const mockPush = jest.fn();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/attendance/lessons"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
  useParams: jest.fn(() => ({})),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
  }),
}));

let mockPermissions = ["read", "create", "update"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "teacher@test.com",
        full_name: "Test Teacher",
        is_admin: false,
        groups: [{ app_name: "attendance", permissions: mockPermissions }],
      },
      accessToken: "token",
    },
  }),
}));

let mockOutbox: { id: string; state: string }[] = [];
jest.mock("@/lib/offline/use-offline", () => ({
  useOfflineState: () => ({ ready: true, outbox: mockOutbox, waiting: 0, attention: 0 }),
}));

jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => null }));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    put: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
    getBlob: jest.fn(),
  },
}));

import { ApiError, apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const put = apiClient.put as jest.Mock;
const post = apiClient.post as jest.Mock;

const TODAY = new Date().toISOString().slice(0, 10);
const P2 = { id: "p2", name: "Period 2", sequence: 2, start_time: "08:40:00", end_time: "09:20:00" };
const ZERO = { present: 0, absent: 0, late: 0, excused: 0, total: 0 };

const line = (id: string, name: string) => ({
  student_id: id,
  student_number: `STU-${id}`,
  full_name: name,
  status: "present" as const,
  minutes_late: null,
  reason: null,
  recorded: false,
  in_class: true,
});

function lessonSheet(overrides: Partial<LessonSheet> = {}): LessonSheet {
  return {
    id: null,
    exists: false,
    class_id: "class-1",
    class_name: "Primary 3A",
    academic_year: { id: "year-1", name: "2025/26" },
    date: TODAY,
    weekday: "Thursday",
    term: { id: "term-2", name: "Term 2" },
    period: P2,
    class_subject_id: "cs-fre",
    subject: "French",
    is_elective: true,
    teacher: { id: "t-efua", name: "Efua Sarpong" },
    room: "Room 12",
    may_take: true,
    why_not_mine: null,
    can_take: true,
    why_not: null,
    notes: null,
    taken_by: null,
    taken_at: null,
    updated_at: null,
    counts: ZERO,
    lines: [line("a", "Ama Owusu")],
    mode: "lesson",
    skip_notices_enabled: true,
    ...overrides,
  };
}

function dayLesson(overrides: Partial<DayLesson> = {}): DayLesson {
  return {
    class_id: "class-1",
    class_name: "Primary 3A",
    grade_level: "Primary 3",
    period: P2,
    class_subject_id: "cs-eng",
    subject: "English",
    teacher: { id: "t-efua", name: "Efua Sarpong" },
    room: "Room 12",
    mine: true,
    taken: false,
    register_id: null,
    counts: ZERO,
    taken_by: null,
    taken_at: null,
    ...overrides,
  };
}

function lessonDay(overrides: Partial<LessonDay> = {}): LessonDay {
  const items = overrides.items ?? [dayLesson()];
  return {
    date: TODAY,
    weekday: "Thursday",
    mode: "lesson",
    is_school_day: true,
    why_not: null,
    has_mine: true,
    lessons_total: 3,
    lessons_taken: 1,
    total: items.length,
    page: 1,
    size: 50,
    pages: 1,
    ...overrides,
    items,
  };
}

function common(path: string) {
  if (path.startsWith("/school/academic-years")) {
    return Promise.resolve([{ id: "year-1", name: "2025/26", is_current: true, terms: [] }]);
  }
  if (path.startsWith("/school/classes/options")) {
    return Promise.resolve([{ id: "class-1", name: "Primary 3A", academic_year: "2025/26" }]);
  }
  if (path.startsWith("/school/teachers/options")) {
    return Promise.resolve([{ id: "t-efua", name: "Efua Sarpong" }]);
  }
  if (path.startsWith("/attendance/settings")) {
    return Promise.resolve({ id: "set-1", mode: "lesson" });
  }
  return undefined;
}

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read", "create", "update"];
  mockSearchParams = new URLSearchParams();
});

// ── Settings ──────────────────────────────────────────────────────────────────

describe("Attendance settings", () => {
  it("saves a new mode and is refused to non-managers", async () => {
    mockPermissions = ["read", "create", "update", "delete", "configure"];
    get.mockImplementation((path: string) =>
      path.startsWith("/attendance/settings")
        ? Promise.resolve({ id: "set-1", mode: "daily" })
        : common(path),
    );
    put.mockResolvedValue({ id: "set-1", mode: "lesson" });
    render(<AttendanceSettingsContent />);
    const save = await screen.findByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: /By lesson/ }));
    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith("/attendance/settings", { mode: "lesson" }),
    );
  });

  it("is not open to a teacher", async () => {
    get.mockImplementation((path: string) => common(path));
    render(<AttendanceSettingsContent />);
    expect(screen.queryByRole("radio", { name: /By lesson/ })).not.toBeInTheDocument();
  });
});

// ── The day's lessons ─────────────────────────────────────────────────────────

describe("Today's lessons", () => {
  it("defaults to the teacher's own lessons and opens one", async () => {
    get.mockImplementation((path: string) => {
      const found = common(path);
      if (found) return found;
      if (path.startsWith("/attendance/lessons")) {
        return Promise.resolve(
          lessonDay({
            items: [
              dayLesson(),
              dayLesson({
                class_subject_id: "cs-fre",
                subject: "French",
                period: { ...P2, id: "p3", name: "Period 3", sequence: 3 },
                taken: true,
                register_id: "lr-1",
                counts: { present: 1, absent: 1, late: 0, excused: 0, total: 2 },
                taken_by: { id: "user-1", name: "Test Teacher" },
                taken_at: `${TODAY}T09:50:00Z`,
              }),
            ],
          }),
        );
      }
      return Promise.resolve(null);
    });
    render(<LessonsDayContent />);
    expect(await screen.findByText("English")).toBeInTheDocument();
    // The full request (after the "do they teach?" probe) asks for theirs.
    await waitFor(() =>
      expect(get.mock.calls.some(([p]) => String(p).includes("mine=true"))).toBe(true),
    );
    expect(screen.getByText("1 of 3 taken")).toBeInTheDocument();
    expect(screen.getByText("1 present · 1 absent")).toBeInTheDocument();
    fireEvent.click(screen.getByText("English"));
    expect(mockPush).toHaveBeenCalledWith(
      `/attendance/lessons/take?class_id=class-1&period_id=p2&date=${TODAY}`,
    );
  });

  it("says so when the school takes the register once a day", async () => {
    get.mockImplementation((path: string) =>
      common(path) ??
      Promise.resolve(lessonDay({ mode: "daily", items: [], lessons_total: 0, lessons_taken: 0 })),
    );
    render(<LessonsDayContent />);
    expect(
      await screen.findByText("This school takes the register once a day."),
    ).toBeInTheDocument();
  });
});

// ── A lesson's register ──────────────────────────────────────────────────────

describe("Taking a lesson register", () => {
  beforeEach(() => {
    mockSearchParams = new URLSearchParams({
      class_id: "class-1",
      period_id: "p2",
      date: TODAY,
    });
  });

  it("sends the lesson's marks with the base it started from", async () => {
    get.mockImplementation((path: string) => common(path) ?? Promise.resolve(lessonSheet()));
    put.mockResolvedValue(
      lessonSheet({ id: "lr-1", exists: true, notices_students: 1, updated_at: "x" }),
    );
    render(<TakeLessonContent />);
    expect(await screen.findByTestId("elective-note")).toHaveTextContent(
      "only the students who take French",
    );
    expect(screen.getByTestId("absence-notice-hint")).toHaveTextContent(
      "at school today but is marked absent from this lesson",
    );
    fireEvent.click(screen.getByRole("button", { name: "Save register" }));
    await waitFor(() => expect(put).toHaveBeenCalled());
    const [path, body] = put.mock.calls[0];
    expect(path).toBe(`/attendance/lesson-sheet?class_id=class-1&period_id=p2&date=${TODAY}`);
    expect(body).toMatchObject({
      base_exists: false,
      base_updated_at: null,
      lines: [{ student_id: "a", status: "present" }],
    });
  });

  it("says when marks for the lesson wait on this device", async () => {
    mockOutbox = [{ id: `lesson:class-1:${TODAY}:p2`, state: "pending" }];
    get.mockImplementation((path: string) => common(path) ?? Promise.resolve(lessonSheet()));
    render(<TakeLessonContent />);
    const banner = await screen.findByTestId("offline-queued");
    expect(banner).toHaveTextContent("saved on this device and not sent yet");
    expect(within(banner).getByRole("link", { name: "Open them on this device" })).toHaveAttribute(
      "href",
      `/offline/registers/lesson?class=class-1&period=p2&date=${TODAY}`,
    );
    mockOutbox = [];
  });

  it("is read-only for a lesson the teacher doesn't teach", async () => {
    get.mockImplementation(
      (path: string) =>
        common(path) ??
        Promise.resolve(
          lessonSheet({
            may_take: false,
            why_not_mine: "You can only take the register of the lessons you teach.",
          }),
        ),
    );
    render(<TakeLessonContent />);
    const save = await screen.findByRole("button", { name: "Save register" });
    expect(save).toBeDisabled();
    expect(save).toHaveAttribute(
      "title",
      "You can only take the register of the lessons you teach.",
    );
  });

  it("shows a conflict from the server in the banner", async () => {
    get.mockImplementation((path: string) => common(path) ?? Promise.resolve(lessonSheet()));
    put.mockRejectedValue(
      new ApiError(
        "The register for Primary 3A, French, Period 2 was saved by someone else.",
        409,
        "register_changed",
      ),
    );
    render(<TakeLessonContent />);
    fireEvent.click(await screen.findByRole("button", { name: "Save register" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("saved by someone else");
  });

  it("says when guardians were emailed", () => {
    expect(savedMessage({ notices_students: 2 }, "lesson")).toBe(
      "Saved. Guardians of 2 students emailed.",
    );
    expect(savedMessage({ notices_students: 0 }, "lesson")).toBe("Saved");
  });
});

// ── The lesson register list ─────────────────────────────────────────────────

describe("Lesson registers", () => {
  it("lists, opens and bulk-deletes", async () => {
    mockPermissions = ["read", "create", "update", "delete"];
    get.mockImplementation((path: string) => {
      const found = common(path);
      if (found) return found;
      return Promise.resolve({
        items: [
          {
            id: "lr-1",
            class_id: "class-1",
            class_name: "Primary 3A",
            academic_year: "2025/26",
            date: TODAY,
            period: P2,
            subject: "English",
            teacher: { id: "t-efua", name: "Efua Sarpong" },
            term_id: "term-2",
            term_name: "Term 2",
            present: 2,
            absent: 1,
            late: 0,
            excused: 0,
            total: 3,
            taken_by: { id: "user-1", name: "Test Teacher" },
            taken_at: `${TODAY}T09:00:00Z`,
          },
        ],
        total: 1,
        page: 1,
        size: 25,
        pages: 1,
      });
    });
    post.mockResolvedValue({ deleted: 1, failed: [] });
    render(<LessonRegisterListContent />);
    const row = (await screen.findByText("English")).closest("tr")!;
    expect(within(row).getByText("Period 2")).toBeInTheDocument();
    fireEvent.click(
      within(row).getByRole("checkbox", { name: /Select the register of Primary 3A, English/ }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Delete (1)" }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete permanently" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/attendance/lesson-registers/bulk-delete", {
        ids: ["lr-1"],
      }),
    );
    expect(await screen.findByText(/1 lesson register deleted/)).toBeInTheDocument();
  });
});

// ── The board and the day register ───────────────────────────────────────────

describe("By lesson elsewhere", () => {
  it("the board counts lessons", async () => {
    get.mockImplementation((path: string) =>
      common(path) ??
      Promise.resolve({
        date: TODAY,
        weekday: "Thursday",
        academic_year: { id: "year-1", name: "2025/26" },
        term: { id: "term-2", name: "Term 2" },
        is_school_day: true,
        why_not: null,
        classes_total: 2,
        classes_taken: 1,
        counts: { present: 20, absent: 1, late: 0, excused: 0, total: 21 },
        classes: [],
        absences: [],
        closure: null,
        mode: "lesson",
        lessons_total: 12,
        lessons_taken: 5,
      }),
    );
    render(<AttendanceToday />);
    expect(await screen.findByText("Lessons taken")).toBeInTheDocument();
    expect(screen.getByText("Worked out from the first lessons")).toBeInTheDocument();
  });

  it("the day register is read-only and links to the lessons", async () => {
    mockSearchParams = new URLSearchParams({ class_id: "class-1" });
    const day: Sheet = {
      id: "reg-1",
      exists: true,
      class_id: "class-1",
      class_name: "Primary 3A",
      academic_year: { id: "year-1", name: "2025/26" },
      date: TODAY,
      weekday: "Thursday",
      term: { id: "term-2", name: "Term 2" },
      can_take: false,
      why_not:
        "This school takes attendance by lesson: the day's register comes from each student's first lesson of the day.",
      notes: null,
      taken_by: null,
      taken_at: null,
      updated_at: null,
      counts: ZERO,
      lines: [line("a", "Ama Owusu")],
      mode: "lesson",
      from_lessons: true,
    };
    get.mockImplementation((path: string) => common(path) ?? Promise.resolve(day));
    render(<TakeRegisterContent />);
    const banner = await screen.findByTestId("by-lesson");
    expect(banner).toHaveTextContent("Marks are taken and corrected on each lesson's register.");
    expect(within(banner).getByRole("link", { name: "Go to the day's lessons" })).toHaveAttribute(
      "href",
      "/attendance/lessons",
    );
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  });
});
