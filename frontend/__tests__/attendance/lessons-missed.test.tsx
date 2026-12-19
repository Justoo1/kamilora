/**
 * The lessons-missed report: one cell per subject reading "absent / marked",
 * "—" where a student wasn't marked, electives noted, students who left
 * muted, sorting through the URL and the server's `sort`, zeros when empty.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { LessonsMissedContent } from "@/components/attendance/LessonsMissedContent";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/attendance/reports/lessons"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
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

const years = [{ id: "y-now", name: "2026/27", is_current: true, terms: [] }];
const term = { id: "t1", name: "Term 1", start_date: "2026-09-08", end_date: "2026-12-18" };
const c = (present: number, absent: number, late = 0, excused = 0) => ({
  present,
  absent,
  late,
  excused,
  total: present + absent + late + excused,
});

const report = {
  class_id: "c1",
  class_name: "Basic 3A",
  academic_year: { id: "y-now", name: "2026/27" },
  term,
  terms: [term],
  registers_taken: 31,
  subjects: [
    { class_subject_id: "cs-math", subject: "Mathematics", is_elective: false, registers: 20 },
    { class_subject_id: "cs-fr", subject: "French", is_elective: true, registers: 10 },
  ],
  students: [
    {
      student_id: "s1",
      student_number: "STU00001",
      full_name: "Ama Mensah",
      subjects: [c(18, 2), c(10, 0)],
      counts: c(28, 2),
      rate: 93.3,
      in_class: true,
    },
    {
      student_id: "s2",
      student_number: "STU00002",
      full_name: "Kofi Boateng",
      subjects: [c(13, 1), c(0, 0)],
      counts: c(13, 1),
      rate: 92.9,
      in_class: false,
    },
  ],
  counts: c(41, 3),
  rate: 93.2,
};

const reportCalls = () =>
  get.mock.calls.map(([p]) => p as string).filter((p) => p.startsWith("/attendance/reports/lessons-missed"));

beforeEach(() => {
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years")) return Promise.resolve(years);
    if (path.startsWith("/school/classes/options"))
      return Promise.resolve([
        { id: "c1", name: "Basic 3A", academic_year: "2026/27", grade_level: "B3", student_count: 2, capacity: null },
      ]);
    if (path.startsWith("/attendance/reports/lessons-missed")) return Promise.resolve(report);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

it("asks for a class first and fetches nothing", async () => {
  render(<LessonsMissedContent />);
  expect(
    await screen.findByText("Pick a class to see the lessons its students missed in a term."),
  ).toBeInTheDocument();
  expect(reportCalls()).toHaveLength(0);
  expect(screen.getByRole("button", { name: "Download PDF" })).toBeDisabled();
});

it("shows each student's lessons missed per subject", async () => {
  mockSearchParams.set("class_id", "c1");
  render(<LessonsMissedContent />);
  expect(await screen.findByText("Lessons missed · Basic 3A")).toBeInTheDocument();
  expect(reportCalls()[0]).toBe("/attendance/reports/lessons-missed?class_id=c1");

  const ama = screen.getByRole("link", { name: "Ama Mensah" }).closest("tr")!;
  expect(within(ama).getByText("2 / 20")).toBeInTheDocument();
  expect(within(ama).getByText("0 / 10")).toBeInTheDocument();
  expect(within(ama).getByText("93.3%")).toBeInTheDocument();

  // Kofi isn't marked in the elective: a dash, not "0 / 0".
  const kofi = screen.getByRole("link", { name: "Kofi Boateng" }).closest("tr")!;
  expect(within(kofi).getByText("—")).toBeInTheDocument();
  expect(within(kofi).getByText("(no longer in the class)")).toBeInTheDocument();

  expect(screen.getByText("* Elective: only the students who take it are marked.")).toBeInTheDocument();
  expect(screen.getByText("31")).toBeInTheDocument(); // lesson registers taken
  expect(screen.getByRole("button", { name: "Download PDF" })).toBeEnabled();
});

it("sorts through the server, ascending then descending", async () => {
  mockSearchParams.set("class_id", "c1");
  render(<LessonsMissedContent />);
  await screen.findByText("Lessons missed · Basic 3A");

  fireEvent.click(screen.getByRole("button", { name: /Missed/ }));
  await waitFor(() =>
    expect(reportCalls()).toContain("/attendance/reports/lessons-missed?class_id=c1&sort=absent"),
  );
  fireEvent.click(screen.getByRole("button", { name: /Missed/ }));
  await waitFor(() =>
    expect(reportCalls()).toContain("/attendance/reports/lessons-missed?class_id=c1&sort=-absent"),
  );
});

it("shows zeros, not dashes, when nothing has been marked", async () => {
  mockSearchParams.set("class_id", "c1");
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years")) return Promise.resolve(years);
    if (path.startsWith("/school/classes/options")) return Promise.resolve([]);
    if (path.startsWith("/attendance/reports/lessons-missed"))
      return Promise.resolve({ ...report, registers_taken: 0, subjects: [], students: [], counts: c(0, 0), rate: null });
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
  render(<LessonsMissedContent />);
  expect(await screen.findByText("No students were in this class during the term.")).toBeInTheDocument();
  expect(screen.getAllByText("0").length).toBeGreaterThanOrEqual(5);
  expect(screen.getByText(/there are no subjects to show/)).toBeInTheDocument();
});
