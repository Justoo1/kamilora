/**
 * The grading scale form against a mocked data layer: ranges follow the
 * lowest scores as they are typed, a scale without a band at 0 is refused
 * before sending, the whole scale is sent at once, and a grade level already
 * on another scale can't be ticked.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { GradingScaleForm } from "@/components/exams/GradingScaleForm";
import * as api from "@/lib/exams";
import * as school from "@/lib/school";
import { bandRanges } from "@/lib/exams";

const PERMS = new Set<string>(["read", "configure"]);
const mockParams: { id?: string } = {};
const push = jest.fn();

jest.mock("@/lib/exams", () => ({
  ...jest.requireActual("@/lib/exams"),
  getGradingScale: jest.fn(),
  createGradingScale: jest.fn(),
  updateGradingScale: jest.fn(),
  deleteGradingScale: jest.fn(),
  listGradingScales: jest.fn(),
}));
jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchGradeLevels: jest.fn(),
  fetchSubjectOptions: jest.fn(),
}));
jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => null }));
const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useParams: () => mockParams,
  usePathname: () => "/exams/config/grading-scales/new",
  useSearchParams: () => mockSearchParams,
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
    has: (action: string) => PERMS.has(action),
  }),
}));

const createGradingScale = api.createGradingScale as jest.Mock;
const getGradingScale = api.getGradingScale as jest.Mock;
const listGradingScales = api.listGradingScales as jest.Mock;
const fetchGradeLevels = school.fetchGradeLevels as jest.Mock;
const fetchSubjectOptions = school.fetchSubjectOptions as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  delete mockParams.id;
  PERMS.clear();
  PERMS.add("read");
  PERMS.add("configure");
  fetchGradeLevels.mockResolvedValue([
    { id: "g1", name: "Primary 1", sequence: 1, is_active: true, class_count: 2 },
    { id: "g2", name: "JHS 1", sequence: 7, is_active: true, class_count: 1 },
  ]);
  fetchSubjectOptions.mockResolvedValue([
    { id: "sub1", name: "English", code: "ENG", description: null, is_core: true, is_active: true, programmes: [], class_count: 1 },
  ]);
  listGradingScales.mockResolvedValue([
    {
      id: "other",
      name: "WAEC 1–9",
      description: null,
      bands: [],
      grade_levels: [{ id: "g2", name: "JHS 1" }],
      is_default: true,
      show_aggregate: true,
    },
  ]);
});

it("works out each band's range from the lowest scores", () => {
  const out = bandRanges([{ min_score: 0 }, { min_score: 75 }, { min_score: 50 }]);
  expect(out.map((b) => [b.min_score, b.max_score])).toEqual([
    [75, 100],
    [50, 74.99],
    [0, 49.99],
  ]);
});

it("refuses a scale with no band at 0, then sends the whole scale", async () => {
  createGradingScale.mockImplementation(async (body) => ({
    id: "new",
    ...body,
    bands: [],
    grade_levels: [],
    aggregate_subjects: [],
  }));
  render(<GradingScaleForm />);

  fireEvent.change(await screen.findByLabelText(/^Name/), { target: { value: "Primary A–F" } });
  fireEvent.change(screen.getByLabelText("Grade of band 1"), { target: { value: "F" } });
  fireEvent.change(screen.getByLabelText("Lowest score of band 1"), { target: { value: "10" } });
  fireEvent.click(screen.getByRole("button", { name: /Add band/ }));
  fireEvent.change(screen.getByLabelText("Grade of band 2"), { target: { value: "A" } });
  fireEvent.change(screen.getByLabelText("Lowest score of band 2"), { target: { value: "80" } });

  // The ranges column follows: A runs to 100, F up to A's start.
  expect(screen.getByText("80 – 100")).toBeInTheDocument();
  expect(screen.getByText("10 – 79.99")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Create" }));
  expect(
    await screen.findByText("One band must start at 0, so every score has a grade."),
  ).toBeInTheDocument();
  expect(createGradingScale).not.toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText("Lowest score of band 1"), { target: { value: "0" } });
  fireEvent.change(screen.getByLabelText("Meaning of band 2"), { target: { value: "Excellent" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "Primary 1" }));
  fireEvent.click(screen.getByRole("button", { name: "Create" }));

  await waitFor(() =>
    expect(createGradingScale).toHaveBeenCalledWith({
      name: "Primary A–F",
      description: null,
      bands: [
        { grade: "F", min_score: 0, interpretation: null, points: null },
        { grade: "A", min_score: 80, interpretation: "Excellent", points: null },
      ],
      grade_level_ids: ["g1"],
      show_aggregate: false,
      aggregate_subject_ids: [],
      aggregate_best_of: 0,
      is_default: false,
    }),
  );
  await waitFor(() => expect(push).toHaveBeenCalledWith("/exams/config/grading-scales/new"));
});

it("flags two bands with the same grade", async () => {
  render(<GradingScaleForm />);
  fireEvent.change(await screen.findByLabelText(/^Name/), { target: { value: "Dup" } });
  fireEvent.change(screen.getByLabelText("Grade of band 1"), { target: { value: "A" } });
  fireEvent.click(screen.getByRole("button", { name: /Add band/ }));
  fireEvent.change(screen.getByLabelText("Grade of band 2"), { target: { value: "a" } });
  fireEvent.change(screen.getByLabelText("Lowest score of band 2"), { target: { value: "50" } });
  fireEvent.click(screen.getByRole("button", { name: "Create" }));
  expect(await screen.findByText("Grade a is used twice.")).toBeInTheDocument();
  expect(createGradingScale).not.toHaveBeenCalled();
});

it("won't tick a grade level graded on another scale, and says which", async () => {
  render(<GradingScaleForm />);
  const jhs = await screen.findByRole("checkbox", { name: "JHS 1" });
  await waitFor(() => expect(jhs).toBeDisabled());
  expect(screen.getByText("Graded on WAEC 1–9.")).toBeInTheDocument();
});

it("keeps the default scale from being deleted", async () => {
  mockParams.id = "s1";
  getGradingScale.mockResolvedValue({
    id: "s1",
    name: "Standard",
    description: null,
    bands: [
      { id: "b1", grade: "A1", min_score: 75, max_score: 100, interpretation: "Excellent", points: 1 },
      { id: "b2", grade: "F9", min_score: 0, max_score: 74.99, interpretation: "Fail", points: 9 },
    ],
    grade_levels: [],
    is_default: true,
    show_aggregate: false,
    aggregate_subjects: [],
    aggregate_best_of: 0,
  });
  render(<GradingScaleForm />);
  const del = await screen.findByRole("button", { name: "Delete" });
  expect(del).toBeDisabled();
  expect(del).toHaveAttribute(
    "title",
    "The default scale can't be deleted. Make another scale the default first.",
  );
  expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
});
