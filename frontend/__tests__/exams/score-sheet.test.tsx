/**
 * The score sheet (`/exams/scores?term_id=&class_subject_id=`).
 *
 * What a teacher relies on: a cell takes a mark, ABS or EX and refuses
 * anything else (never rounding it); only changed cells are sent; a server
 * error lands on the cell it is about; a locked sheet (published reports)
 * can't be edited and says why; students no longer on the subject are
 * shown but never sent.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ScoreSheetContent, cellText, parseCell, splitSaveErrors } from "@/components/exams/ScoreSheetContent";
import type { Sheet, SheetStudent } from "@/lib/exams";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/exams/scores"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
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
        groups: [{ app_name: "exams", permissions: mockPermissions }],
      },
      accessToken: "token",
    },
  }),
}));

let mockOutbox: { id: string }[] = [];
jest.mock("@/lib/offline/use-offline", () => ({
  useOfflineState: () => ({ ready: true, supported: true, unlocked: false, online: true, outbox: mockOutbox, waiting: 0, attention: 0, profile: null }),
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
    postForm: jest.fn(),
  },
}));

import { ApiError, apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const put = apiClient.put as jest.Mock;

const result = { class_score: null, exam_score: null, total: null, grade: null, interpretation: null, points: null, position: null, missing: 0 };

function student(id: string, name: string, overrides: Partial<SheetStudent> = {}): SheetStudent {
  return { id, student_number: `S-${id}`, full_name: name, in_class: true, scores: {}, result, ...overrides };
}

function sheet(overrides: Partial<Sheet> = {}): Sheet {
  return {
    class_subject_id: "cs-1",
    school_class: { id: "class-1", name: "Primary 3A" },
    subject: { id: "sub-1", name: "Mathematics" },
    term: { id: "term-1", name: "Term 1" },
    academic_year: { id: "year-1", name: "2025/26" },
    teacher: { id: "t-1", name: "Test Teacher" },
    is_elective: false,
    class_score_weight: 30,
    exam_weight: 70,
    scale: { id: "scale-1", name: "Standard" },
    assessments: [
      { id: "a-test", name: "Class test 1", type: { id: "ty-1", name: "Class test" }, component: "class_score", max_marks: 20, date: null },
      { id: "a-exam", name: "End of term", type: { id: "ty-2", name: "End of term exam" }, component: "exam", max_marks: 100, date: null },
    ],
    students: [
      student("ama", "Ama Owusu", {
        scores: { "a-test": { status: "scored", score: 12, remark: "Good" } },
        result: { ...result, class_score: 18, total: 18, grade: "F9", position: 1, missing: 1 },
      }),
      student("efua", "Efua Asare", { in_class: false, scores: { "a-test": { status: "absent", score: null, remark: null } } }),
      student("kofi", "Kofi Mensah"),
    ],
    locked: false,
    can_edit: true,
    read_only_reason: null,
    ...overrides,
  };
}

function serve(s: Sheet) {
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years"))
      return Promise.resolve([
        {
          id: "year-1",
          name: "2025/26",
          is_current: true,
          terms: [{ id: "term-1", name: "Term 1", sequence: 1, start_date: "2025-09-01", end_date: "2025-12-15", is_current: true, state: "active" }],
        },
      ]);
    if (path.startsWith("/exams/class-subjects/options"))
      return Promise.resolve([
        {
          id: "cs-1",
          name: "Primary 3A · Mathematics",
          school_class: { id: "class-1", name: "Primary 3A" },
          subject: { id: "sub-1", name: "Mathematics" },
          academic_year: { id: "year-1", name: "2025/26" },
          teacher: null,
          is_elective: false,
          can_score: true,
        },
      ]);
    if (path.startsWith("/exams/sheet")) return Promise.resolve(s);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read", "create", "update"];
  mockOutbox = [];
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  mockSearchParams.set("term_id", "term-1");
  mockSearchParams.set("class_subject_id", "cs-1");
});

describe("parseCell", () => {
  it("reads a mark, ABS and EX, and blank as not entered", () => {
    expect(parseCell("14.5", 20)).toEqual({ status: "scored", score: 14.5 });
    expect(parseCell(" abs ", 20)).toEqual({ status: "absent", score: null });
    expect(parseCell("EX", 20)).toEqual({ status: "exempt", score: null });
    expect(parseCell("", 20)).toEqual({ status: null, score: null });
    expect(parseCell("0", 20)).toEqual({ status: "scored", score: 0 });
  });

  it("refuses letters, a third decimal, a negative and a mark above the maximum", () => {
    expect(parseCell("abc", 20).error).toMatch(/Enter a mark/);
    expect(parseCell("12.345", 20).error).toBe("A mark has at most 2 decimal places.");
    expect(parseCell("-3", 20).error).toBe("A mark can't be negative.");
    expect(parseCell("21", 20).error).toBe("A mark can't be above 20.");
  });

  it("shows saved scores the way they are typed", () => {
    expect(cellText({ status: "scored", score: 12.5, remark: null })).toBe("12.5");
    expect(cellText({ status: "absent", score: null, remark: null })).toBe("ABS");
    expect(cellText(undefined)).toBe("");
  });
});

it("sends only the cells that changed, keeping a score's remark", async () => {
  serve(sheet());
  put.mockResolvedValue(sheet());
  render(<ScoreSheetContent />);
  await screen.findByText("Ama Owusu");
  expect(get).toHaveBeenCalledWith("/exams/sheet?class_subject_id=cs-1&term_id=term-1");

  fireEvent.change(screen.getByLabelText("Class test 1 for Ama Owusu"), { target: { value: "15" } });
  fireEvent.change(screen.getByLabelText("End of term for Kofi Mensah"), { target: { value: "abs" } });
  fireEvent.click(screen.getByRole("button", { name: "Save scores" }));

  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  const [path, body] = put.mock.calls[0];
  expect(path).toBe("/exams/sheet?class_subject_id=cs-1&term_id=term-1");
  expect(body.scores).toEqual([
    { assessment_id: "a-test", student_id: "ama", status: "scored", score: 15, remark: "Good" },
    { assessment_id: "a-exam", student_id: "kofi", status: "absent", score: null, remark: null },
  ]);
});

it("clears a score with status null", async () => {
  serve(sheet());
  put.mockResolvedValue(sheet());
  render(<ScoreSheetContent />);
  await screen.findByText("Ama Owusu");
  fireEvent.change(screen.getByLabelText("Class test 1 for Ama Owusu"), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "Save scores" }));
  await waitFor(() => expect(put).toHaveBeenCalled());
  expect(put.mock.calls[0][1].scores).toEqual([
    { assessment_id: "a-test", student_id: "ama", status: null, score: null, remark: null },
  ]);
});

it("refuses a bad cell under it and keeps Save disabled until it is fixed", async () => {
  serve(sheet());
  render(<ScoreSheetContent />);
  await screen.findByText("Ama Owusu");
  const cell = screen.getByLabelText("Class test 1 for Kofi Mensah");
  fireEvent.change(cell, { target: { value: "25" } });

  expect(within(screen.getByTestId("row-kofi")).getByText("A mark can't be above 20.")).toBeInTheDocument();
  const save = screen.getByRole("button", { name: "Save scores" });
  expect(save).toBeDisabled();
  expect(save).toHaveAttribute("title", "Fix the 1 cell marked in red first");
  // Nothing was rounded or dropped: the text is what was typed.
  expect(cell).toHaveValue("25");

  fireEvent.change(cell, { target: { value: "19.5" } });
  expect(save).toBeEnabled();
});

it("puts a server error on the cell it was sent for", async () => {
  serve(sheet());
  put.mockRejectedValue(
    new ApiError("Not saved", 422, null, {
      fields: {
        "scores.1.score": "Kofi Mensah, End of term: score can't be above 100.",
        scores: "Term reports were published meanwhile.",
      },
    }),
  );
  render(<ScoreSheetContent />);
  await screen.findByText("Ama Owusu");
  fireEvent.change(screen.getByLabelText("Class test 1 for Ama Owusu"), { target: { value: "13" } });
  fireEvent.change(screen.getByLabelText("End of term for Kofi Mensah"), { target: { value: "60" } });
  fireEvent.click(screen.getByRole("button", { name: "Save scores" }));

  const message = await screen.findByText("Kofi Mensah, End of term: score can't be above 100.");
  expect(screen.getByTestId("row-kofi")).toContainElement(message);
  expect(screen.getByRole("alert")).toHaveTextContent("Term reports were published meanwhile.");
});

it("shows a student no longer on the subject greyed, read-only and never sent", async () => {
  serve(sheet());
  render(<ScoreSheetContent />);
  await screen.findByText("Ama Owusu");
  const row = within(screen.getByTestId("row-efua"));
  expect(row.getByText(/No longer takes this subject/)).toBeInTheDocument();
  expect(row.getByText("ABS")).toBeInTheDocument();
  expect(screen.queryByLabelText("Class test 1 for Efua Asare")).not.toBeInTheDocument();
});

it("locks the sheet when the term reports are published, saying why", async () => {
  serve(sheet({ locked: true, can_edit: false, read_only_reason: "Term reports for Primary 3A are published. Reopen them to change scores." }));
  render(<ScoreSheetContent />);
  await screen.findByText("Ama Owusu");
  expect(screen.getByRole("status")).toHaveTextContent("Reopen them to change scores.");
  expect(screen.getByLabelText("Class test 1 for Ama Owusu")).toBeDisabled();
  expect(screen.getByRole("button", { name: "Save scores" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: /Import/ })).not.toBeInTheDocument();
});

it("offers to add the first assessment when there are none", async () => {
  serve(sheet({ assessments: [] }));
  render(<ScoreSheetContent />);
  const link = await screen.findByRole("link", { name: "Add the first assessment" });
  expect(link).toHaveAttribute("href", "/exams/assessments/new?class_subject_id=cs-1&term_id=term-1");
});

it("maps errors it can't place to the banner", () => {
  const split = splitSaveErrors(new ApiError("Nope", 409, null, null), []);
  expect(split.banner).toEqual(["Nope"]);
  expect(split.cells).toEqual({});
});

it("says when score changes for this sheet wait on this device, linking to them", async () => {
  mockOutbox = [{ id: "scores:cs-other:term-1" }, { id: "scores:cs-1:term-1" }];
  serve(sheet());
  render(<ScoreSheetContent />);
  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent("Score changes for this sheet are saved on this device and not sent yet.");
  expect(within(note).getByRole("link", { name: "See them" })).toHaveAttribute(
    "href",
    "/offline/scores/sheet?cs=cs-1&term=term-1",
  );
});

it("says nothing about this device when only other sheets have changes waiting", async () => {
  mockOutbox = [{ id: "scores:cs-other:term-1" }, { id: "register:class-1:2026-01-14" }];
  serve(sheet());
  render(<ScoreSheetContent />);
  await screen.findByText("Ama Owusu");
  expect(screen.queryByRole("note")).not.toBeInTheDocument();
});
