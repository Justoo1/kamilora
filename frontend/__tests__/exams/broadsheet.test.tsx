/**
 * The class broadsheet (`/exams/results?class_id=&term_id=`): published vs
 * live figures, a blank for a subject the student doesn't take, the
 * aggregate only when the scale shows one, and sorting that keeps students
 * without a result at the bottom.
 */

import { render, screen, within } from "@/test-utils";
import { BroadsheetContent, sortStudents } from "@/components/exams/BroadsheetContent";
import type { Broadsheet, BroadsheetStudent } from "@/lib/exams";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/exams/results"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
  useParams: jest.fn(() => ({})),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ settings: { timezone: "UTC" }, formatDate: (s: string) => s, formatDateTime: (s: string) => s }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u", email: "e", full_name: "n", is_admin: false, groups: [{ app_name: "exams", permissions: ["read"] }] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), getBlob: jest.fn() },
}));

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;

const r = (total: number | null, grade: string | null, position: number | null) => ({
  class_score: total === null ? null : 20,
  exam_score: total === null ? null : total - 20,
  total,
  grade,
  interpretation: null,
  points: null,
  position,
  missing: 0,
});

function st(id: string, name: string, overrides: Partial<BroadsheetStudent> = {}): BroadsheetStudent {
  return {
    id,
    student_number: `S-${id}`,
    full_name: name,
    subjects: {},
    subjects_taken: 0,
    total: null,
    average: null,
    position: null,
    aggregate: null,
    aggregate_note: null,
    subjects_passed: 0,
    missing: 0,
    ...overrides,
  };
}

function broadsheet(overrides: Partial<Broadsheet> = {}): Broadsheet {
  return {
    school_class: { id: "class-1", name: "JHS 3A" },
    term: { id: "term-1", name: "Term 1" },
    academic_year: { id: "year-1", name: "2025/26" },
    grade_level: { id: "gl", name: "JHS 3" },
    scale: { id: "s", name: "Standard" },
    show_aggregate: true,
    class_score_weight: 30,
    exam_weight: 70,
    pass_mark: 50,
    subjects: [
      { class_subject_id: "cs-math", subject: { id: "m", name: "Mathematics" }, code: "MATH", is_elective: false },
      { class_subject_id: "cs-fm", subject: { id: "f", name: "Further Mathematics" }, code: "FMATH", is_elective: true },
    ],
    students: [
      st("kofi", "Kofi Mensah", { subjects: { "cs-math": r(60, "C4", 2) }, total: 60, average: 60, position: 2, aggregate: null, aggregate_note: "Needs 1 more subject" }),
      st("ama", "Ama Owusu", { subjects: { "cs-math": r(80, "A1", 1), "cs-fm": r(70, "B2", 1) }, total: 150, average: 75, position: 1, aggregate: 3 }),
      st("yaw", "Yaw Boateng"),
    ],
    missing_scores: 2,
    published: false,
    report_set_id: "set-1",
    ...overrides,
  };
}

function serve(b: Broadsheet) {
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years"))
      return Promise.resolve([
        { id: "year-1", name: "2025/26", is_current: true, terms: [{ id: "term-1", name: "Term 1", is_current: true }] },
      ]);
    if (path.startsWith("/school/classes/options"))
      return Promise.resolve([{ id: "class-1", name: "JHS 3A", academic_year: "2025/26", grade_level: "JHS 3", student_count: 3, capacity: null }]);
    if (path.startsWith("/exams/results/class")) return Promise.resolve(b);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  for (const k of [...mockSearchParams.keys()]) mockSearchParams.delete(k);
  mockSearchParams.set("class_id", "class-1");
  mockSearchParams.set("term_id", "term-1");
});

it("ranks by position, keeps students with no result last, and marks live figures", async () => {
  serve(broadsheet());
  render(<BroadsheetContent />);
  await screen.findByText("Ama Owusu");
  expect(get).toHaveBeenCalledWith("/exams/results/class?class_id=class-1&term_id=term-1");
  expect(screen.getByText("Live — not published")).toBeInTheDocument();
  expect(screen.getByText(/2 scores are not entered yet/)).toBeInTheDocument();

  const rows = screen.getAllByTestId(/^student-/).map((el) => el.getAttribute("data-testid"));
  expect(rows).toEqual(["student-ama", "student-kofi", "student-yaw"]);

  // Kofi doesn't take Further Mathematics: the cell says so, it isn't a zero.
  const kofi = within(screen.getByTestId("student-kofi"));
  expect(kofi.getByTitle("Doesn't take Further Mathematics")).toBeInTheDocument();
  // The aggregate, and why there is none.
  expect(within(screen.getByTestId("student-ama")).getByText("3")).toBeInTheDocument();
  expect(kofi.getByTitle("Needs 1 more subject")).toHaveTextContent("—");
});

it("says when the figures are the published ones and hides the aggregate when the scale has none", async () => {
  serve(broadsheet({ published: true, show_aggregate: false }));
  render(<BroadsheetContent />);
  await screen.findByText("Ama Owusu");
  expect(screen.getByText("Published figures")).toBeInTheDocument();
  expect(screen.queryByText("Aggregate")).not.toBeInTheDocument();
  expect(screen.queryByText(/not entered yet/)).not.toBeInTheDocument();
});

it("sorts by name or average either way, results-less students always last", () => {
  const students = broadsheet().students;
  expect(sortStudents(students, { sort: "name", dir: "asc" }).map((s) => s.id)).toEqual(["ama", "kofi", "yaw"]);
  expect(sortStudents(students, { sort: "average", dir: "asc" }).map((s) => s.id)).toEqual(["kofi", "ama", "yaw"]);
  expect(sortStudents(students, { sort: "average", dir: "desc" }).map((s) => s.id)).toEqual(["ama", "kofi", "yaw"]);
});
