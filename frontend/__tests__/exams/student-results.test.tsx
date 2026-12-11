/**
 * A student's results (the panel on `/exams/students/[id]` and the school
 * student page's Exams tab): a table per term with the average, "3rd of
 * 40", the aggregate when there is one, and the term report's status.
 */

import { render, screen, within } from "@/test-utils";
import { StudentResultsPanel, positionOf } from "@/components/exams/StudentResultsPanel";
import type { StudentResults } from "@/lib/exams";

let mockPermissions = ["read"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u", email: "e", full_name: "n", is_admin: false, groups: [{ app_name: "exams", permissions: mockPermissions }] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn() },
}));

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;

const result = (total: number, grade: string, position: number, missing = 0) => ({
  class_score: 25,
  exam_score: total - 25,
  total,
  grade,
  interpretation: "Good",
  points: 3,
  position,
  missing,
});

const results: StudentResults = {
  student: { id: "st-1", name: "Ama Owusu" },
  student_number: "S-001",
  academic_year: { id: "year-1", name: "2025/26" },
  terms: [
    {
      term: { id: "term-1", name: "Term 1" },
      academic_year: { id: "year-1", name: "2025/26" },
      school_class: { id: "c1", name: "JHS 3A" },
      report_set_id: "set-1",
      report_id: "rep-1",
      report_status: "published",
      subjects: [
        { subject: { id: "m", name: "Mathematics" }, result: result(78.5, "B2", 3) },
        { subject: { id: "e", name: "English" }, result: result(64, "C4", 11, 1) },
      ],
      total: 142.5,
      average: 71.25,
      position: 3,
      out_of: 40,
      aggregate: 6,
    },
    {
      term: { id: "term-2", name: "Term 2" },
      academic_year: { id: "year-1", name: "2025/26" },
      school_class: { id: "c1", name: "JHS 3A" },
      report_set_id: null,
      report_id: null,
      report_status: null,
      subjects: [],
      total: null,
      average: null,
      position: null,
      out_of: 40,
      aggregate: null,
    },
  ],
};

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read"];
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years"))
      return Promise.resolve([{ id: "year-1", name: "2025/26", is_current: true, terms: [] }]);
    if (path.startsWith("/exams/results/student")) return Promise.resolve(results);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

it("shows each term's subjects, position out of the class and report status", async () => {
  render(<StudentResultsPanel studentId="st-1" />);
  const term1 = within(await screen.findByTestId("term-term-1"));
  expect(get).toHaveBeenCalledWith("/exams/results/student?student_id=st-1");
  expect(term1.getByText("3rd of 40")).toBeInTheDocument();
  expect(term1.getByText("71.25")).toBeInTheDocument();
  expect(term1.getByText("6")).toBeInTheDocument();
  expect(term1.getByText("Report published")).toBeInTheDocument();
  expect(term1.getByRole("link", { name: "Open term reports" })).toHaveAttribute("href", "/exams/reports/set-1");
  expect(term1.getByText("78.5")).toBeInTheDocument();
  expect(term1.getByText("11th")).toBeInTheDocument();
  expect(term1.getByText("1 not entered")).toBeInTheDocument();

  const term2 = within(screen.getByTestId("term-term-2"));
  expect(term2.getByText("No term report")).toBeInTheDocument();
  expect(term2.getByText("No subjects in this term.")).toBeInTheDocument();
});

it("says so instead of loading for someone without exams access", () => {
  mockPermissions = [];
  render(<StudentResultsPanel studentId="st-1" />);
  expect(screen.getByText("You don't have access to exam results.")).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});

it("words positions", () => {
  expect(positionOf(1, 30)).toBe("1st of 30");
  expect(positionOf(22, 30)).toBe("22nd of 30");
  expect(positionOf(null, 30)).toBe("—");
});
