/**
 * A student's attendance panel: the "Lessons" section appears only when the
 * school takes registers by lesson, with marks per subject and every lesson
 * not marked present (labels, not codes; dates in the company's format).
 */

import { render, screen, within } from "@/test-utils";
import { StudentAttendancePanel } from "@/components/attendance/StudentAttendancePanel";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/attendance/students/s1"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => `d:${iso}`,
    formatDateTime: (iso: string) => iso,
  }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "head@test.com",
        full_name: "Head Teacher",
        is_admin: false,
        groups: [{ app_name: "attendance", permissions: ["read"] }],
      },
      accessToken: "token",
    },
  }),
}));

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

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const zero = { present: 0, absent: 0, late: 0, excused: 0, total: 0 };

const summary = {
  student_id: "s1",
  student_number: "STU00001",
  full_name: "Ama Mensah",
  academic_year: { id: "y1", name: "2026/27" },
  terms: [],
  counts: zero,
  rate: null,
  days: [],
};

function serve(body: object) {
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years"))
      return Promise.resolve([{ id: "y1", name: "2026/27", is_current: true, terms: [] }]);
    if (path.startsWith("/attendance/summary/student")) return Promise.resolve(body);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
}

beforeEach(() => jest.clearAllMocks());

it("leaves the lessons out when the school takes one register a day", async () => {
  serve({ ...summary, lessons_in_use: false });
  render(<StudentAttendancePanel studentId="s1" />);
  expect(await screen.findByText("Days not present (0)")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Lessons" })).not.toBeInTheDocument();
});

it("shows marks per subject and the lessons not attended", async () => {
  serve({
    ...summary,
    lessons_in_use: true,
    lesson_subjects: [
      {
        class_subject_id: "cs1",
        subject: "Mathematics",
        counts: { present: 10, absent: 2, late: 1, excused: 1, total: 14 },
        rate: 78.6,
      },
    ],
    missed_lessons: [
      {
        register_id: "r1",
        class_id: "c1",
        period_id: "p2",
        date: "2026-12-15",
        period: "Period 2",
        start_time: "08:40:00",
        subject: "Mathematics",
        class_name: "Basic 3A",
        status: "late",
        minutes_late: 12,
        reason: "Bus was late",
      },
      {
        register_id: "r2",
        class_id: "c1",
        period_id: "p1",
        date: "2026-12-14",
        period: "Period 1",
        start_time: "08:00:00",
        subject: "Mathematics",
        class_name: "Basic 3A",
        status: "absent",
        minutes_late: null,
        reason: null,
      },
    ],
  });
  render(<StudentAttendancePanel studentId="s1" />);
  expect(await screen.findByRole("heading", { name: "Lessons" })).toBeInTheDocument();

  const row = screen.getByText("78.6%").closest("tr")!;
  expect(within(row).getByText("Mathematics")).toBeInTheDocument();
  expect(within(row).getByText("14")).toBeInTheDocument();

  expect(screen.getByText("Lessons not present (2)")).toBeInTheDocument();
  const late = screen.getByText("d:2026-12-15").closest("tr")!;
  expect(within(late).getByText("Late")).toBeInTheDocument();
  expect(within(late).getByText("12 min")).toBeInTheDocument();
  expect(within(late).getByText("Bus was late")).toBeInTheDocument();
  expect(within(late).getByText("Period 2")).toBeInTheDocument();
  expect(within(late).getByRole("link", { name: "d:2026-12-15" })).toHaveAttribute(
    "href",
    "/attendance/lessons/take?class_id=c1&period_id=p2&date=2026-12-15",
  );
  const absent = screen.getByText("d:2026-12-14").closest("tr")!;
  expect(within(absent).getByText("Absent")).toBeInTheDocument();
  expect(screen.queryByText("absent")).not.toBeInTheDocument();
});

it("says so when no lesson has been marked yet", async () => {
  serve({ ...summary, lessons_in_use: true, lesson_subjects: [], missed_lessons: [] });
  render(<StudentAttendancePanel studentId="s1" />);
  expect(await screen.findByRole("heading", { name: "Lessons" })).toBeInTheDocument();
  expect(screen.getAllByText("Not marked on any lesson register in 2026/27 yet.")).toHaveLength(2);
  expect(screen.getByText("Lessons not present (0)")).toBeInTheDocument();
});
