/**
 * Assessments against a mocked data layer: the list sends its URL filters
 * and sort to the server and won't delete a locked assessment; the form
 * offers only the class subjects the user may score, checks the date is in
 * the term, sends a new assessment whole, and shows a published one
 * read-only with the reason.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { AssessmentForm } from "@/components/exams/AssessmentForm";
import { AssessmentListContent } from "@/components/exams/AssessmentListContent";
import * as api from "@/lib/exams";
import type { Assessment } from "@/lib/exams";
import * as school from "@/lib/school";

const PERMS = new Set<string>();
const mockParams: { id?: string } = {};
let mockSearch = new URLSearchParams();
const push = jest.fn();

jest.mock("@/lib/exams", () => ({
  ...jest.requireActual("@/lib/exams"),
  listAssessments: jest.fn(),
  getAssessment: jest.fn(),
  createAssessment: jest.fn(),
  updateAssessment: jest.fn(),
  deleteAssessment: jest.fn(),
  bulkDeleteAssessments: jest.fn(),
  listAssessmentTypes: jest.fn(),
  listClassSubjectOptions: jest.fn(),
}));
jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchAcademicYears: jest.fn(),
  fetchClassOptions: jest.fn(),
  fetchSubjectOptions: jest.fn(),
}));
jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => null }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useParams: () => mockParams,
  usePathname: () => "/exams/assessments",
  useSearchParams: () => mockSearch,
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => `d:${iso}`,
    formatDateTime: (iso: string) => iso,
  }),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { is_admin: false, groups: [] } } }),
}));
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: PERMS.has("read"),
    canCreate: PERMS.has("create"),
    canUpdate: PERMS.has("update"),
    canDelete: PERMS.has("delete"),
    canSeePersonalData: false,
    has: (action: string) => PERMS.has(action),
  }),
}));

const listAssessments = api.listAssessments as jest.Mock;
const getAssessment = api.getAssessment as jest.Mock;
const createAssessment = api.createAssessment as jest.Mock;
const listAssessmentTypes = api.listAssessmentTypes as jest.Mock;
const listClassSubjectOptions = api.listClassSubjectOptions as jest.Mock;

const YEAR = {
  id: "y1",
  name: "2025/26",
  start_date: "2025-09-01",
  end_date: "2026-07-31",
  is_current: true,
  state: "active",
  class_count: 2,
  student_count: 40,
  terms: [
    {
      id: "term1",
      name: "Term 1",
      sequence: 1,
      start_date: "2025-09-08",
      end_date: "2025-12-12",
      is_current: true,
      state: "active",
    },
  ],
};

function assessment(overrides: Partial<Assessment>): Assessment {
  return {
    id: "a1",
    name: "Class test 1",
    school_class: { id: "c1", name: "Primary 3A" },
    class_subject_id: "cs1",
    subject: { id: "sub1", name: "Mathematics" },
    term: { id: "term1", name: "Term 1" },
    academic_year: { id: "y1", name: "2025/26" },
    type: { id: "t1", name: "Class test" },
    component: "class_score",
    date: "2025-10-01",
    max_marks: 20,
    description: null,
    teacher: { id: "tch1", name: "Ama Owusu" },
    scores_entered: 12,
    scores_expected: 30,
    locked: false,
    can_edit: true,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  window.history.replaceState(null, "", "/");
  delete mockParams.id;
  mockSearch = new URLSearchParams();
  PERMS.clear();
  ["read", "create", "update", "delete"].forEach((p) => PERMS.add(p));
  (school.fetchAcademicYears as jest.Mock).mockResolvedValue([YEAR]);
  (school.fetchClassOptions as jest.Mock).mockResolvedValue([]);
  (school.fetchSubjectOptions as jest.Mock).mockResolvedValue([]);
  listAssessmentTypes.mockResolvedValue([
    { id: "t1", name: "Class test", component: "class_score", sequence: 10, is_active: true, assessment_count: 1 },
    { id: "t2", name: "Old quiz", component: "class_score", sequence: 20, is_active: false, assessment_count: 0 },
  ]);
  listAssessments.mockResolvedValue({
    items: [
      assessment({}),
      assessment({ id: "a2", name: "End of term", locked: true, component: "exam" }),
    ],
    total: 2,
    page: 1,
    size: 25,
    pages: 1,
  });
  listClassSubjectOptions.mockResolvedValue([
    {
      id: "cs1",
      name: "Primary 3A · Mathematics",
      school_class: { id: "c1", name: "Primary 3A" },
      subject: { id: "sub1", name: "Mathematics" },
      academic_year: { id: "y1", name: "2025/26" },
      teacher: null,
      is_elective: false,
      can_score: true,
    },
    {
      id: "cs2",
      name: "Primary 3A · English",
      school_class: { id: "c1", name: "Primary 3A" },
      subject: { id: "sub2", name: "English" },
      academic_year: { id: "y1", name: "2025/26" },
      teacher: null,
      is_elective: false,
      can_score: false,
    },
  ]);
});

describe("Assessment list", () => {
  it("sends the year, the 'my subjects' filter and the sort to the server", async () => {
    render(<AssessmentListContent />);
    await screen.findByText("Class test 1");
    expect(listAssessments).toHaveBeenLastCalledWith(
      expect.objectContaining({ academic_year_id: "y1", page: 1, size: 25, sort: undefined }),
    );

    fireEvent.click(screen.getByRole("checkbox", { name: "My subjects" }));
    await waitFor(() =>
      expect(listAssessments).toHaveBeenLastCalledWith(expect.objectContaining({ mine: true })),
    );

    fireEvent.click(screen.getByRole("button", { name: /Out of/ }));
    await waitFor(() =>
      expect(listAssessments).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "max_marks" }),
      ),
    );
  });

  it("won't delete an assessment whose term reports are published", async () => {
    render(<AssessmentListContent />);
    const locked = await screen.findByRole("button", {
      name: "Delete End of term, Primary 3A Mathematics",
    });
    expect(locked).toBeDisabled();
    expect(locked).toHaveAttribute(
      "title",
      "Term reports are published: reopen them to delete this assessment.",
    );
    expect(
      screen.getByRole("button", { name: "Delete Class test 1, Primary 3A Mathematics" }),
    ).toBeEnabled();
    // Progress, and the score sheet link for the term.
    expect(screen.getAllByText("12 / 30")).toHaveLength(2);
    expect(screen.getAllByRole("link", { name: "Enter scores" })[0]).toHaveAttribute(
      "href",
      "/exams/scores?class_subject_id=cs1&term_id=term1",
    );
  });

  it("hides delete and New to a teacher without those rights", async () => {
    PERMS.delete("delete");
    PERMS.delete("create");
    render(<AssessmentListContent />);
    await screen.findByText("Class test 1");
    expect(screen.queryByRole("button", { name: /^Delete / })).toBeNull();
    expect(screen.queryByRole("button", { name: "New Assessment" })).toBeNull();
  });
});

describe("Assessment form", () => {
  async function pick(label: RegExp, option: string) {
    fireEvent.click(screen.getByLabelText(label));
    fireEvent.mouseDown(await screen.findByText(option));
  }

  it("offers only subjects the user may score, and sends a new assessment", async () => {
    createAssessment.mockResolvedValue(assessment({ id: "new-a" }));
    render(<AssessmentForm />);

    // Opens on the current term.
    await waitFor(() =>
      expect(listClassSubjectOptions).toHaveBeenCalledWith({ term_id: "term1" }),
    );
    fireEvent.click(screen.getByLabelText(/Class subject/));
    expect(await screen.findByText("Primary 3A · Mathematics")).toBeInTheDocument();
    expect(screen.queryByText("Primary 3A · English")).toBeNull();
    fireEvent.mouseDown(screen.getByText("Primary 3A · Mathematics"));

    await pick(/^Type/, "Class test — Class score");
    // An inactive type is not offered.
    fireEvent.click(screen.getByLabelText(/^Type/));
    expect(screen.queryByText(/Old quiz/)).toBeNull();
    fireEvent.click(screen.getByLabelText(/^Type/));

    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: " Class test 2 " } });
    fireEvent.change(screen.getByLabelText(/Out of/), { target: { value: "20.5a" } });
    expect(screen.getByLabelText(/Out of/)).toHaveValue("20.5");
    fireEvent.change(screen.getByLabelText(/^Date/), { target: { value: "2026-01-10" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(
      await screen.findByText("Date must be within Term 1 (d:2025-09-08 – d:2025-12-12)."),
    ).toBeInTheDocument();
    expect(createAssessment).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/^Date/), { target: { value: "2025-10-15" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() =>
      expect(createAssessment).toHaveBeenCalledWith({
        class_subject_id: "cs1",
        term_id: "term1",
        type_id: "t1",
        name: "Class test 2",
        date: "2025-10-15",
        max_marks: 20.5,
        description: null,
      }),
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/exams/assessments/new-a"));
  });

  it("lists every missing required field at once", async () => {
    render(<AssessmentForm />);
    await waitFor(() => expect(listClassSubjectOptions).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByText("Class subject is required.")).toBeInTheDocument();
    expect(screen.getByText("Type is required.")).toBeInTheDocument();
    expect(screen.getByText("Name is required.")).toBeInTheDocument();
    expect(screen.getByText("Out of is required.")).toBeInTheDocument();
  });

  it("shows a published assessment read-only, with the reason", async () => {
    mockParams.id = "a2";
    getAssessment.mockResolvedValue(assessment({ id: "a2", name: "End of term", locked: true }));
    render(<AssessmentForm />);
    expect(
      await screen.findByText(/term reports are published, so this assessment and its scores are read-only/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
    expect(screen.getByLabelText(/^Name/)).toBeDisabled();
    expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "View scores" })).toHaveAttribute(
      "href",
      "/exams/scores?class_subject_id=cs1&term_id=term1",
    );
  });

  it("prefills the term and class subject from the score sheet's link", async () => {
    mockSearch = new URLSearchParams("term_id=term1&class_subject_id=cs1");
    render(<AssessmentForm />);
    expect(await screen.findByText("Primary 3A · Mathematics")).toBeInTheDocument();
  });
});
