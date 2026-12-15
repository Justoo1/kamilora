/**
 * One score sheet kept on this device (`/offline/scores/sheet?cs=&term=`).
 *
 * What a teacher relies on: a cell shows the change saved on this device
 * (marked "not sent") over the downloaded score; a cell is read exactly as
 * online (refused, never rounded) with every problem under its cell at
 * once; only changed cells are saved, each against the downloaded cell as
 * its base; read-only and locked sheets can't be edited and say why; what
 * the server sent back is settled here (conflicts, refused, locked); and
 * changes can be discarded after a confirmation.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import OfflineScoreSheetPage from "@/app/(dashboard)/offline/scores/sheet/page";
import type { Sheet, SheetStudent } from "@/lib/exams";
import type { OutboxSummary } from "@/lib/offline/outbox";
import type { ExamsBundle, ScoresChange } from "@/lib/offline/types";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/offline/scores/sheet"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
  useParams: jest.fn(() => ({})),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => `D(${iso})`,
    formatDateTime: (iso: string) => `DT(${iso})`,
  }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "offline", user: { id: "user-1", name: "Test Teacher" } } }),
}));

jest.mock("@/components/offline/OfflineGate", () => ({
  OfflineGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

jest.mock("@/lib/offline/use-bundle", () => ({
  useOfflineBundle: jest.fn(),
  useOutboxEntry: jest.fn(),
}));

jest.mock("@/lib/offline/use-offline", () => ({
  useOfflineState: jest.fn(() => ({ ready: true, supported: true, unlocked: true, online: false, outbox: [], waiting: 0, attention: 0, profile: null })),
}));

jest.mock("@/lib/offline/outbox", () => ({
  ...jest.requireActual("@/lib/offline/outbox"),
  saveScoreCells: jest.fn(),
  resolveScores: jest.fn(),
  discardEntry: jest.fn(),
  readEntry: jest.fn(),
}));

jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), post: jest.fn(), put: jest.fn(), patch: jest.fn(), delete: jest.fn() },
}));

import { apiClient } from "@/lib/api-client";
import { discardEntry, resolveScores, saveScoreCells } from "@/lib/offline/outbox";
import { useOfflineBundle, useOutboxEntry } from "@/lib/offline/use-bundle";
import { toast } from "@/lib/toast";

const useBundle = useOfflineBundle as jest.Mock;
const useEntry = useOutboxEntry as jest.Mock;
const save = saveScoreCells as jest.Mock;
const resolve = resolveScores as jest.Mock;
const discard = discardEntry as jest.Mock;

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
      student("kofi", "Kofi Mensah", { scores: { "a-exam": { status: "scored", score: 40, remark: null } } }),
    ],
    locked: false,
    can_edit: true,
    read_only_reason: null,
    ...overrides,
  };
}

function bundle(sheets: Sheet[] = [sheet()]): ExamsBundle {
  return { generated_at: "2026-01-10T08:00:00Z", term: { id: "term-1", name: "Term 1" }, sheets };
}

function entry(state: OutboxSummary["state"], change: Partial<ScoresChange> = {}) {
  return {
    summary: {
      id: "scores:cs-1:term-1",
      kind: "scores",
      state,
      userId: "user-1",
      classId: "class-1",
      className: "Primary 3A",
      date: null,
      classSubjectId: "cs-1",
      termId: "term-1",
      subject: "Mathematics",
      termName: "Term 1",
      createdAt: "2026-01-11T08:00:00Z",
      updatedAt: "2026-01-11T08:00:00Z",
      attempts: 1,
    } satisfies OutboxSummary,
    change: {
      classSubjectId: "cs-1",
      termId: "term-1",
      subject: "Mathematics",
      className: "Primary 3A",
      termName: "Term 1",
      recordedAt: "2026-01-11T08:00:00Z",
      // Kofi's exam: 40 downloaded, 55 queued.
      cells: {
        "a-exam:kofi": {
          assessment_id: "a-exam",
          student_id: "kofi",
          status: "scored",
          score: 55,
          remark: null,
          base: { status: "scored", score: 40, remark: null },
        },
      },
      ...change,
    } satisfies ScoresChange,
  };
}

function serve(s: Sheet = sheet(), queued: ReturnType<typeof entry> | null = null) {
  useBundle.mockReturnValue({ data: bundle([s]), loading: false, error: null });
  useEntry.mockReturnValue({ data: queued, loading: false, error: null });
}

const saveButton = () => screen.getByRole("button", { name: "Save on this device" });

beforeEach(() => {
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  mockSearchParams.set("cs", "cs-1");
  mockSearchParams.set("term", "term-1");
  save.mockResolvedValue({ id: "scores:cs-1:term-1" });
  resolve.mockResolvedValue({ id: "scores:cs-1:term-1" });
  discard.mockResolvedValue(undefined);
});

it("shows the queued change over the downloaded score, marked not sent, from the device only", () => {
  serve(sheet(), entry("pending"));
  render(<OfflineScoreSheetPage />);
  expect(useEntry).toHaveBeenCalledWith("scores:cs-1:term-1");

  const kofiExam = screen.getByLabelText("End of term for Kofi Mensah");
  expect(kofiExam).toHaveValue("55");
  expect(within(screen.getByTestId("cell-a-exam:kofi")).getByText("not sent")).toBeInTheDocument();
  expect(screen.getByLabelText("Class test 1 for Ama Owusu")).toHaveValue("12");
  expect(within(screen.getByTestId("cell-a-test:ama")).queryByText("not sent")).not.toBeInTheDocument();
  expect(within(screen.getByTestId("cell-a-test:ama")).getByText("Good")).toBeInTheDocument();

  // Max marks in the heading, results as downloaded and said to be worked out again.
  expect(screen.getByText("out of 20")).toBeInTheDocument();
  expect(screen.getByText("out of 100")).toBeInTheDocument();
  expect(screen.getByText("(as downloaded)")).toBeInTheDocument();
  expect(screen.getByText(/worked out again when the scores are sent/)).toBeInTheDocument();
  expect(within(screen.getByTestId("row-ama")).getByText("F9")).toBeInTheDocument();

  // The banner: kept on the device, sent when connected, the queue's state.
  const note = screen.getByRole("note");
  expect(note).toHaveTextContent("sent automatically when it's connected");
  expect(note).toHaveTextContent("1 score change not sent yet");
  expect(note).toHaveTextContent("Waiting to sync");
  expect(screen.getByText(/downloaded DT\(2026-01-10T08:00:00Z\)/)).toBeInTheDocument();
  expect(apiClient.get).not.toHaveBeenCalled();
});

it("keeps Save disabled until something changes, then saves only the changed cells against the downloaded base", async () => {
  serve(sheet(), entry("pending"));
  render(<OfflineScoreSheetPage />);
  expect(saveButton()).toBeDisabled();
  expect(saveButton()).toHaveAttribute("title", "Nothing has changed yet");

  fireEvent.change(screen.getByLabelText("Class test 1 for Ama Owusu"), { target: { value: "15" } });
  fireEvent.change(screen.getByLabelText("Class test 1 for Kofi Mensah"), { target: { value: "abs" } });
  expect(saveButton()).toBeEnabled();
  fireEvent.click(saveButton());

  await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  const [ref, cells, baseOf] = save.mock.calls[0];
  expect(ref).toEqual({
    classSubjectId: "cs-1",
    termId: "term-1",
    classId: "class-1",
    className: "Primary 3A",
    subject: "Mathematics",
    termName: "Term 1",
  });
  // Kofi's queued exam score was not touched, so it is not sent again.
  expect(cells).toEqual([
    { assessment_id: "a-test", student_id: "ama", status: "scored", score: 15, remark: "Good" },
    { assessment_id: "a-test", student_id: "kofi", status: "absent", score: null, remark: null },
  ]);
  // The base is the downloaded cell, not the queued one.
  expect(baseOf("a-test", "ama")).toEqual({ status: "scored", score: 12, remark: "Good" });
  expect(baseOf("a-exam", "kofi")).toEqual({ status: "scored", score: 40, remark: null });
  expect(baseOf("a-test", "kofi")).toBeNull();
  expect(resolve).not.toHaveBeenCalled();
  await waitFor(() => expect(toast).toHaveBeenCalledWith("Saved on this device: 2 score changes"));
});

it("clears a score with status null, its remark going with it", async () => {
  serve();
  render(<OfflineScoreSheetPage />);
  fireEvent.change(screen.getByLabelText("Class test 1 for Ama Owusu"), { target: { value: "" } });
  fireEvent.click(saveButton());
  await waitFor(() => expect(save).toHaveBeenCalled());
  expect(save.mock.calls[0][1]).toEqual([
    { assessment_id: "a-test", student_id: "ama", status: null, score: null, remark: null },
  ]);
});

it("shows every problem at once under its cell and keeps Save disabled until they are fixed", () => {
  serve();
  render(<OfflineScoreSheetPage />);
  const kofi = screen.getByLabelText("Class test 1 for Kofi Mensah");
  fireEvent.change(kofi, { target: { value: "25" } });
  fireEvent.change(screen.getByLabelText("End of term for Ama Owusu"), { target: { value: "12.345" } });
  fireEvent.change(screen.getByLabelText("Class test 1 for Ama Owusu"), { target: { value: "abc" } });

  expect(within(screen.getByTestId("cell-a-test:kofi")).getByText("A mark can't be above 20.")).toBeInTheDocument();
  expect(within(screen.getByTestId("cell-a-exam:ama")).getByText("A mark has at most 2 decimal places.")).toBeInTheDocument();
  expect(within(screen.getByTestId("cell-a-test:ama")).getByText(/Enter a mark, ABS for absent or EX for exempt/)).toBeInTheDocument();
  expect(screen.getByText(/3 cells can't be saved as typed/)).toBeInTheDocument();
  expect(saveButton()).toBeDisabled();
  expect(saveButton()).toHaveAttribute("title", "Fix the 3 cells marked in red first");
  // Nothing rounded or dropped.
  expect(kofi).toHaveValue("25");

  fireEvent.change(kofi, { target: { value: "-1" } });
  expect(within(screen.getByTestId("cell-a-test:kofi")).getByText("A mark can't be negative.")).toBeInTheDocument();
});

it("edits a cell's remark in a dialog and saves it with the score", async () => {
  serve();
  render(<OfflineScoreSheetPage />);
  fireEvent.keyDown(screen.getByRole("button", { name: "More for Class test 1 for Ama Owusu" }), { key: "Enter" });
  const menu = await screen.findByRole("menu");
  fireEvent.click(within(menu).getByRole("menuitem", { name: "Remark…" }));
  const box = await screen.findByRole("textbox", { name: "Remark" });
  expect(box).toHaveValue("Good");
  expect(box).toHaveAttribute("maxLength", "255");
  fireEvent.change(box, { target: { value: "  Much better  " } });
  fireEvent.click(screen.getByRole("button", { name: "Done" }));

  fireEvent.click(saveButton());
  await waitFor(() => expect(save).toHaveBeenCalled());
  expect(save.mock.calls[0][1]).toEqual([
    { assessment_id: "a-test", student_id: "ama", status: "scored", score: 12, remark: "Much better" },
  ]);
});

it("is read-only with the reason when the sheet can't be edited", () => {
  serve(sheet({ can_edit: false, read_only_reason: "Only the subject's teacher enters its scores." }));
  render(<OfflineScoreSheetPage />);
  expect(screen.getByRole("status")).toHaveTextContent("Only the subject's teacher enters its scores.");
  expect(screen.getByLabelText("Class test 1 for Ama Owusu")).toBeDisabled();
  expect(saveButton()).toBeDisabled();
  expect(saveButton()).toHaveAttribute("title", "Only the subject's teacher enters its scores.");
  expect(screen.queryByRole("button", { name: /More for/ })).not.toBeInTheDocument();
});

it("is read-only when the term reports are published", () => {
  serve(sheet({ locked: true, can_edit: false, read_only_reason: "Term reports for Primary 3A are published. Reopen them to change scores." }));
  render(<OfflineScoreSheetPage />);
  expect(screen.getByText("Locked")).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("Reopen them to change scores.");
  expect(screen.getByLabelText("End of term for Kofi Mensah")).toBeDisabled();
});

it("shows a student no longer on the subject read-only", () => {
  serve();
  render(<OfflineScoreSheetPage />);
  const row = within(screen.getByTestId("row-efua"));
  expect(row.getByText(/No longer takes this subject/)).toBeInTheDocument();
  expect(row.getByText("ABS")).toBeInTheDocument();
  expect(screen.queryByLabelText("Class test 1 for Efua Asare")).not.toBeInTheDocument();
});

it("settles conflicts: a choice per cell, then the choices go back in the queue", async () => {
  serve(
    sheet(),
    entry("conflict", {
      cells: {
        "a-exam:kofi": { assessment_id: "a-exam", student_id: "kofi", status: "scored", score: 55, remark: null, base: { status: "scored", score: 48, remark: null } },
        "a-test:ama": { assessment_id: "a-test", student_id: "ama", status: "absent", score: null, remark: null, base: null },
      },
      conflicts: [
        { assessment_id: "a-exam", assessment_name: "End of term", student_id: "kofi", student_name: "Kofi Mensah", yours: { status: "scored", score: 55, remark: null }, theirs: { status: "scored", score: 48, remark: "Re-marked" } },
        { assessment_id: "a-test", assessment_name: "Class test 1", student_id: "ama", student_name: "Ama Owusu", yours: { status: "absent", score: null, remark: null }, theirs: null },
      ],
    }),
  );
  render(<OfflineScoreSheetPage />);
  expect(screen.getByText("2 scores were changed by someone else first")).toBeInTheDocument();
  const kofi = within(screen.getByTestId("conflict-a-exam:kofi"));
  expect(kofi.getByText("Kofi Mensah · End of term")).toBeInTheDocument();
  expect(kofi.getByText("55")).toBeInTheDocument();
  expect(kofi.getByText("48 · “Re-marked”")).toBeInTheDocument();
  const ama = within(screen.getByTestId("conflict-a-test:ama"));
  expect(ama.getByText("ABS (absent)")).toBeInTheDocument();
  expect(ama.getByText("Not entered")).toBeInTheDocument();

  const send = screen.getByRole("button", { name: "Send with these choices" });
  expect(send).toBeDisabled();
  expect(send).toHaveAttribute("title", "Choose for all 2 scores left first");

  fireEvent.click(kofi.getByRole("radio", { name: /Yours/ }));
  expect(send).toHaveAttribute("title", "Choose for the 1 score left first");
  fireEvent.click(ama.getByRole("radio", { name: /Theirs/ }));
  expect(send).toBeEnabled();
  fireEvent.click(send);

  await waitFor(() =>
    expect(resolve).toHaveBeenCalledWith("scores:cs-1:term-1", { "a-exam:kofi": "mine", "a-test:ama": "theirs" }),
  );
  await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringMatching(/sent when this device is connected/)));
});

it("for scores locked by published reports, shows the problem, points to the Offline home and allows no edits", () => {
  serve(sheet(), entry("locked", { problem: "Term reports for Primary 3A are published." }));
  render(<OfflineScoreSheetPage />);
  const alert = screen.getByRole("alert");
  expect(alert).toHaveTextContent("Term reports for Primary 3A are published.");
  expect(within(alert).getByRole("link", { name: "Offline home" })).toHaveAttribute("href", "/offline");
  expect(screen.getByRole("note")).toHaveTextContent("Scores locked");
  expect(screen.getByLabelText("End of term for Kofi Mensah")).toBeDisabled();
  expect(saveButton()).toBeDisabled();
});

it("for refused scores, shows the problem, and saving a correction puts them back to be sent", async () => {
  serve(sheet(), entry("refused", { problem: "Kofi Mensah, End of term: score can't be above 50." }));
  render(<OfflineScoreSheetPage />);
  expect(screen.getByRole("alert")).toHaveTextContent("score can't be above 50.");
  fireEvent.change(screen.getByLabelText("End of term for Kofi Mensah"), { target: { value: "45" } });
  fireEvent.click(saveButton());
  // saveScoreCells itself puts a refused sheet back to pending (core.test.ts).
  await waitFor(() => expect(save).toHaveBeenCalled());
  expect(resolve).not.toHaveBeenCalled();
  expect(save.mock.calls[0][1]).toEqual([
    { assessment_id: "a-exam", student_id: "kofi", status: "scored", score: 45, remark: null },
  ]);
});

it("discards the queued changes only after a confirmation", async () => {
  serve(sheet(), entry("pending"));
  render(<OfflineScoreSheetPage />);
  fireEvent.click(screen.getByRole("button", { name: "Discard changes" }));
  const dialog = screen.getByRole("dialog");
  expect(dialog).toHaveTextContent("Discard the 1 score change for Primary 3A · Mathematics");
  expect(discard).not.toHaveBeenCalled();

  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(discard).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole("button", { name: "Discard changes" }));
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Discard" }));
  await waitFor(() => expect(discard).toHaveBeenCalledWith("scores:cs-1:term-1"));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("offers no Discard changes when nothing is queued", () => {
  serve();
  render(<OfflineScoreSheetPage />);
  expect(screen.queryByRole("button", { name: "Discard changes" })).not.toBeInTheDocument();
  expect(screen.getByRole("note")).not.toHaveTextContent("not sent yet");
});

it("shows Not found for a sheet this device doesn't keep", () => {
  mockSearchParams.set("cs", "cs-unknown");
  serve();
  useEntry.mockReturnValue({ data: null, loading: false, error: null });
  render(<OfflineScoreSheetPage />);
  expect(screen.getByText(/doesn't exist or was deleted/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back to Score sheets" })).toHaveAttribute("href", "/offline/scores");
});

it("points to the Offline home when the sheet is gone but its changes still wait", () => {
  serve(sheet(), entry("pending"));
  useBundle.mockReturnValue({ data: bundle([]), loading: false, error: null });
  render(<OfflineScoreSheetPage />);
  expect(screen.getByText("This score sheet is no longer kept on this device")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Offline home" })).toHaveAttribute("href", "/offline");
});
