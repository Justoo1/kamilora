/**
 * The Exams dashboard against a mocked data layer: zeros, not dashes, for a
 * term with nothing entered; a teacher's own subjects link to their score
 * sheets; each class shows its report status.
 */

import { render, screen } from "@/test-utils";
import { ExamsDashboard } from "@/components/exams/ExamsDashboard";
import * as api from "@/lib/exams";
import * as school from "@/lib/school";

jest.mock("@/lib/exams", () => ({
  ...jest.requireActual("@/lib/exams"),
  getDashboard: jest.fn(),
}));
jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchAcademicYears: jest.fn(),
}));
const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/exams",
  useSearchParams: () => mockSearchParams,
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
  }),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { is_admin: false, groups: [] } } }),
}));
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: true,
    canCreate: false,
    canUpdate: false,
    canDelete: false,
    canSeePersonalData: false,
    has: (action: string) => action === "read",
  }),
}));

const getDashboard = api.getDashboard as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  (school.fetchAcademicYears as jest.Mock).mockResolvedValue([]);
});

it("shows zeros for a term with nothing entered", async () => {
  getDashboard.mockResolvedValue({
    term: { id: "term1", name: "Term 1" },
    academic_year: { id: "y1", name: "2025/26" },
    term_start: "2025-09-08",
    term_end: "2025-12-12",
    classes: [],
    my_subjects: [],
    reports_published: 0,
    reports_total: 0,
  });
  render(<ExamsDashboard />);
  expect(await screen.findByText("0%")).toBeInTheDocument();
  expect(screen.getByText("0 of 0")).toBeInTheDocument();
  expect(screen.getByText("0 / 0")).toBeInTheDocument();
  expect(screen.getByText("No classes in this term's academic year.")).toBeInTheDocument();
  expect(screen.queryByText("My subjects")).toBeNull();
});

it("links my subjects to their score sheets and shows each class's report status", async () => {
  getDashboard.mockResolvedValue({
    term: { id: "term1", name: "Term 1" },
    academic_year: { id: "y1", name: "2025/26" },
    term_start: null,
    term_end: null,
    classes: [
      {
        school_class: { id: "c1", name: "Primary 3A" },
        grade_level: { id: "g3", name: "Primary 3" },
        subjects: 6,
        assessments: 10,
        scores_entered: 150,
        scores_expected: 300,
        report_set_id: "rs1",
        report_status: "published",
      },
      {
        school_class: { id: "c2", name: "Primary 3B" },
        grade_level: { id: "g3", name: "Primary 3" },
        subjects: 6,
        assessments: 0,
        scores_entered: 0,
        scores_expected: 0,
        report_set_id: null,
        report_status: null,
      },
    ],
    my_subjects: [
      {
        class_subject_id: "cs1",
        name: "Primary 3A · Mathematics",
        assessments: 3,
        scores_entered: 60,
        scores_expected: 90,
        locked: true,
      },
    ],
    reports_published: 1,
    reports_total: 2,
  });
  render(<ExamsDashboard />);
  const card = await screen.findByRole("link", { name: /Primary 3A · Mathematics/ });
  expect(card).toHaveAttribute("href", "/exams/scores?class_subject_id=cs1&term_id=term1");
  expect(screen.getByText("Locked")).toBeInTheDocument();
  expect(screen.getByText("Published")).toBeInTheDocument();
  expect(screen.getByText("Not started")).toBeInTheDocument();
  expect(screen.getByText("1 / 2")).toBeInTheDocument();
  expect(screen.getByText("50%")).toBeInTheDocument();
});
