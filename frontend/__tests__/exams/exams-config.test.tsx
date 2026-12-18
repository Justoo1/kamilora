/**
 * Exams configuration screens against a mocked data layer: the weights
 * always add up to 100, a used assessment type can't be deleted and says
 * why, the comment bank checks a range before sending and keeps one tab per
 * kind, and a reader sees no edit controls.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AssessmentTypeList } from "@/components/exams/AssessmentTypeList";
import { CommentBank } from "@/components/exams/CommentBank";
import { ExamSettingsForm } from "@/components/exams/ExamSettingsForm";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/exams";
import type { AssessmentType, CommentTemplate } from "@/lib/exams";

const PERMS = new Set<string>();

jest.mock("@/lib/exams", () => ({
  ...jest.requireActual("@/lib/exams"),
  getSettings: jest.fn(),
  updateSettings: jest.fn(),
  listGradingScales: jest.fn(),
  listAssessmentTypes: jest.fn(),
  createAssessmentType: jest.fn(),
  updateAssessmentType: jest.fn(),
  deleteAssessmentType: jest.fn(),
  listCommentTemplates: jest.fn(),
  createCommentTemplate: jest.fn(),
  updateCommentTemplate: jest.fn(),
  deleteCommentTemplate: jest.fn(),
}));
const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/exams/config",
  useSearchParams: () => mockSearchParams,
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

const getSettings = api.getSettings as jest.Mock;
const updateSettings = api.updateSettings as jest.Mock;
const listGradingScales = api.listGradingScales as jest.Mock;
const listAssessmentTypes = api.listAssessmentTypes as jest.Mock;
const createAssessmentType = api.createAssessmentType as jest.Mock;
const listCommentTemplates = api.listCommentTemplates as jest.Mock;
const createCommentTemplate = api.createCommentTemplate as jest.Mock;

function type(overrides: Partial<AssessmentType>): AssessmentType {
  return {
    id: "t1",
    name: "Class test",
    component: "class_score",
    sequence: 10,
    is_active: true,
    assessment_count: 0,
    ...overrides,
  };
}

function template(overrides: Partial<CommentTemplate>): CommentTemplate {
  return {
    id: "c1",
    kind: "class_teacher",
    min_average: 80,
    max_average: 100,
    body: "An excellent term.",
    is_active: true,
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  window.history.replaceState(null, "", "/");
  PERMS.clear();
  ["read", "configure"].forEach((p) => PERMS.add(p));
  getSettings.mockResolvedValue({
    class_score_weight: 30,
    exam_weight: 70,
    pass_mark: 50,
    default_scale: { id: "s1", name: "Standard" },
  });
  listGradingScales.mockResolvedValue([
    {
      id: "s1",
      name: "Standard",
      description: null,
      bands: [],
      grade_levels: [],
      is_default: true,
      show_aggregate: false,
    },
  ]);
  listAssessmentTypes.mockResolvedValue([
    type({}),
    type({ id: "t2", name: "End of term exam", component: "exam", sequence: 50, assessment_count: 4 }),
  ]);
  listCommentTemplates.mockResolvedValue([
    template({}),
    template({ id: "c2", kind: "head", body: "Keep it up.", min_average: 70, max_average: 79.99 }),
  ]);
});

describe("Exam settings", () => {
  it("fills in the other weight so the two add up to 100, and saves", async () => {
    updateSettings.mockImplementation(async (body) => ({
      class_score_weight: body.class_score_weight,
      exam_weight: body.exam_weight,
      pass_mark: body.pass_mark,
      default_scale: { id: "s1", name: "Standard" },
    }));
    render(<ExamSettingsForm />);
    const classWeight = await screen.findByLabelText(/Class score weight/);
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();

    fireEvent.change(classWeight, { target: { value: "40" } });
    expect(screen.getByLabelText(/Exam weight/)).toHaveValue(60);
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(updateSettings).toHaveBeenCalledWith({
        class_score_weight: 40,
        exam_weight: 60,
        pass_mark: 50,
        default_scale_id: "s1",
        report_card_photos: true,
      }),
    );
  });

  it("turns photos on report cards off", async () => {
    render(<ExamSettingsForm />);
    const box = await screen.findByLabelText("Photos on report cards");
    expect(box).toBeChecked();
    fireEvent.click(box);
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(updateSettings).toHaveBeenCalledWith(
        expect.objectContaining({ report_card_photos: false }),
      ),
    );
  });

  it("refuses a pass mark over 100 before sending", async () => {
    render(<ExamSettingsForm />);
    const pass = await screen.findByLabelText(/Pass mark/);
    fireEvent.change(pass, { target: { value: "120" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Pass mark must be 100 or less.")).toBeInTheDocument();
    expect(updateSettings).not.toHaveBeenCalled();
  });

  it("is read-only without configure", async () => {
    PERMS.delete("configure");
    render(<ExamSettingsForm />);
    expect(await screen.findByLabelText(/Class score weight/)).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  });
});

describe("Assessment types", () => {
  it("adds a type that counts towards the exam score", async () => {
    createAssessmentType.mockResolvedValue(type({ id: "t3", name: "Mock exam", component: "exam" }));
    render(<AssessmentTypeList />);
    await screen.findByText("End of term exam");

    fireEvent.click(screen.getByRole("button", { name: "New Type" }));
    expect(screen.getByLabelText("Order")).toHaveValue(60);
    fireEvent.change(screen.getByLabelText("Type name"), { target: { value: "  Mock exam " } });
    fireEvent.change(screen.getByLabelText("Counts towards"), { target: { value: "exam" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(createAssessmentType).toHaveBeenCalledWith({
        name: "Mock exam",
        component: "exam",
        sequence: 60,
        is_active: true,
      }),
    );
  });

  it("shows a duplicate name under the name field", async () => {
    createAssessmentType.mockRejectedValue(
      new ApiError("An assessment type named 'Class test' already exists.", 409, "conflict", {
        fields: { name: "An assessment type named 'Class test' already exists." },
      }),
    );
    render(<AssessmentTypeList />);
    await screen.findByText("End of term exam");
    fireEvent.click(screen.getByRole("button", { name: "New Type" }));
    fireEvent.change(screen.getByLabelText("Type name"), { target: { value: "class test" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    const message = await screen.findByText("An assessment type named 'Class test' already exists.");
    expect(screen.getByLabelText("Type name").closest("td")).toContainElement(message);
  });

  it("won't delete a type assessments use, and says why", async () => {
    render(<AssessmentTypeList />);
    const del = await screen.findByRole("button", { name: "Delete End of term exam" });
    expect(del).toBeDisabled();
    expect(del).toHaveAttribute("title", "Used by 4 assessments. Mark it inactive instead.");
    expect(screen.getByRole("button", { name: "Delete Class test" })).toBeEnabled();
  });

  it("shows no edit controls to a reader", async () => {
    PERMS.delete("configure");
    render(<AssessmentTypeList />);
    await screen.findByText("End of term exam");
    expect(screen.queryByRole("button", { name: "New Type" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit Class test" })).toBeNull();
  });
});

describe("Comment bank", () => {
  it("lists one kind per tab", async () => {
    render(<CommentBank />);
    expect(await screen.findByText("An excellent term.")).toBeInTheDocument();
    expect(screen.queryByText("Keep it up.")).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "Head teacher (1)" }));
    expect(await screen.findByText("Keep it up.")).toBeInTheDocument();
    expect(screen.queryByText("An excellent term.")).toBeNull();
  });

  it("checks the range inside the dialog before sending", async () => {
    createCommentTemplate.mockResolvedValue(template({ id: "c3" }));
    render(<CommentBank />);
    await screen.findByText("An excellent term.");
    fireEvent.click(screen.getByRole("button", { name: "New Comment" }));
    const dialog = screen.getByRole("dialog");

    fireEvent.change(within(dialog).getByLabelText(/Lowest average/), { target: { value: "70" } });
    fireEvent.change(within(dialog).getByLabelText(/Highest average/), { target: { value: "60" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      within(dialog).getByText("Highest average must be at least the lowest average."),
    ).toBeInTheDocument();
    // Both missing fields at once: the comment too.
    expect(within(dialog).getByText("Comment is required.")).toBeInTheDocument();
    expect(createCommentTemplate).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByLabelText(/Highest average/), { target: { value: "79.99" } });
    fireEvent.change(within(dialog).getByLabelText(/Comment/), { target: { value: " Very good. " } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(createCommentTemplate).toHaveBeenCalledWith({
        kind: "class_teacher",
        min_average: 70,
        max_average: 79.99,
        body: "Very good.",
        is_active: true,
      }),
    );
  });
});
