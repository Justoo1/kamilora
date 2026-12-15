/**
 * The score sheets kept on this device (`/offline/scores`).
 *
 * What a teacher relies on: the list reads only the device (no API), shows
 * each downloaded sheet with its assessments, students and the changes not
 * sent yet with their state, says why a sheet is read-only, and says plainly
 * why there is nothing to show (no Exams access, between terms, nothing to
 * score). Search and sort work on the downloaded list and live in the URL.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import OfflineScoresPage from "@/app/(dashboard)/offline/scores/page";
import type { Sheet, SheetStudent } from "@/lib/exams";
import type { OutboxSummary } from "@/lib/offline/outbox";
import type { ExamsBundle } from "@/lib/offline/types";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/offline/scores"),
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

jest.mock("@/lib/offline/use-offline", () => ({ useOfflineState: jest.fn() }));

jest.mock("@/lib/offline/outbox", () => ({
  ...jest.requireActual("@/lib/offline/outbox"),
  readEntry: jest.fn(),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), post: jest.fn(), put: jest.fn(), patch: jest.fn(), delete: jest.fn() },
}));

import { apiClient } from "@/lib/api-client";
import { readEntry } from "@/lib/offline/outbox";
import { useOfflineBundle } from "@/lib/offline/use-bundle";
import { useOfflineState } from "@/lib/offline/use-offline";

const useBundle = useOfflineBundle as jest.Mock;
const useState_ = useOfflineState as jest.Mock;
const read = readEntry as jest.Mock;

const result = { class_score: null, exam_score: null, total: null, grade: null, interpretation: null, points: null, position: null, missing: 0 };

function student(id: string, inClass = true): SheetStudent {
  return { id, student_number: `S-${id}`, full_name: `Student ${id}`, in_class: inClass, scores: {}, result };
}

function sheet(cs: string, className: string, subject: string, overrides: Partial<Sheet> = {}): Sheet {
  return {
    class_subject_id: cs,
    school_class: { id: `class-${className}`, name: className },
    subject: { id: `sub-${subject}`, name: subject },
    term: { id: "term-1", name: "Term 1" },
    academic_year: { id: "year-1", name: "2025/26" },
    teacher: { id: "t-1", name: "Test Teacher" },
    is_elective: false,
    class_score_weight: 30,
    exam_weight: 70,
    scale: null,
    assessments: [
      { id: `${cs}-a1`, name: "Test 1", type: { id: "ty", name: "Test" }, component: "class_score", max_marks: 20, date: null },
    ],
    students: [student("a"), student("b")],
    locked: false,
    can_edit: true,
    read_only_reason: null,
    ...overrides,
  };
}

function bundle(sheets: Sheet[], term: ExamsBundle["term"] = { id: "term-1", name: "Term 1" }): ExamsBundle {
  return { generated_at: "2026-01-10T08:00:00Z", term, sheets };
}

function summary(cs: string, state: OutboxSummary["state"]): OutboxSummary {
  return {
    id: `scores:${cs}:term-1`,
    kind: "scores",
    state,
    userId: "user-1",
    classId: "c",
    className: "x",
    date: null,
    classSubjectId: cs,
    termId: "term-1",
    subject: "x",
    termName: "Term 1",
    createdAt: "2026-01-11T08:00:00Z",
    updatedAt: "2026-01-11T08:00:00Z",
    attempts: 0,
  };
}

function offline(outbox: OutboxSummary[] = [], downloadedAt: string | null = "2026-01-10T08:00:00Z") {
  useState_.mockReturnValue({
    ready: true,
    supported: true,
    unlocked: true,
    online: false,
    outbox,
    waiting: 0,
    attention: 0,
    profile: { userId: "user-1", userName: "Test Teacher", downloadedAt },
  });
}

const SHEETS = [
  sheet("cs-math", "Primary 3A", "Mathematics", {
    assessments: [
      { id: "m1", name: "Test 1", type: { id: "ty", name: "Test" }, component: "class_score", max_marks: 20, date: null },
      { id: "m2", name: "Exam", type: { id: "ty2", name: "Exam" }, component: "exam", max_marks: 100, date: null },
    ],
    students: [student("a"), student("b"), student("c", false)],
  }),
  sheet("cs-eng", "Primary 3A", "English"),
  sheet("cs-sci", "Primary 4B", "Science", {
    locked: true,
    can_edit: false,
    read_only_reason: "Term reports for Primary 4B are published. Reopen them to change scores.",
  }),
];

beforeEach(() => {
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  window.history.replaceState(null, "", "/offline/scores");
  read.mockResolvedValue(null);
});

/** The subjects in the order the table shows them. */
function order() {
  return screen.getAllByRole("row").slice(1).map((r) => within(r).getByRole("link").textContent);
}

it("lists the downloaded sheets with counts, changes not sent and their state, from the device only", async () => {
  useBundle.mockReturnValue({ data: bundle(SHEETS), loading: false, error: null });
  offline([summary("cs-math", "pending"), summary("cs-eng", "conflict")]);
  read.mockImplementation((id: string) =>
    Promise.resolve({
      summary: {},
      change: { cells: id === "scores:cs-math:term-1" ? { "m1:a": {}, "m2:b": {}, "m1:b": {} } : { "x:a": {} } },
    }),
  );
  render(<OfflineScoresPage />);

  const math = within(await screen.findByTestId("sheet-scores:cs-math:term-1"));
  expect(math.getByRole("link", { name: "Mathematics" })).toHaveAttribute(
    "href",
    "/offline/scores/sheet?cs=cs-math&term=term-1",
  );
  const cells = math.getAllByRole("cell").map((c) => c.textContent);
  // Assessments 2, students in class 2 (one has left the subject), 3 changes not sent.
  expect(cells.slice(2, 5)).toEqual(["2", "2", "0"]);
  await waitFor(() => expect(math.getAllByRole("cell")[4]).toHaveTextContent("3"));
  expect(math.getByText("Waiting to sync")).toBeInTheDocument();

  const eng = within(screen.getByTestId("sheet-scores:cs-eng:term-1"));
  expect(eng.getByText("Changed by someone else")).toBeInTheDocument();
  await waitFor(() => expect(eng.getAllByRole("cell")[4]).toHaveTextContent("1"));

  const sci = within(screen.getByTestId("sheet-scores:cs-sci:term-1"));
  expect(sci.getByText("Locked")).toBeInTheDocument();
  expect(sci.getByText(/Reopen them to change scores/)).toBeInTheDocument();
  expect(sci.getByText("Nothing waiting")).toBeInTheDocument();

  expect(screen.getByText(/Downloaded DT\(2026-01-10T08:00:00Z\)/)).toBeInTheDocument();
  expect(apiClient.get).not.toHaveBeenCalled();
});

it("searches and sorts on the device, keeping both in the URL", async () => {
  useBundle.mockReturnValue({ data: bundle(SHEETS), loading: false, error: null });
  offline();
  render(<OfflineScoresPage />);
  await screen.findByTestId("sheet-scores:cs-math:term-1");
  // Default order: class, then subject.
  expect(order()).toEqual(["English", "Mathematics", "Science"]);

  fireEvent.click(screen.getByRole("button", { name: /^Students/ }));
  expect(order()).toEqual(["English", "Mathematics", "Science"]);
  fireEvent.click(screen.getByRole("button", { name: /^Assessments/ }));
  fireEvent.click(screen.getByRole("button", { name: /^Assessments/ }));
  expect(order()[0]).toBe("Mathematics");
  expect(window.location.search).toBe("?sort=assessments&dir=desc");

  fireEvent.click(screen.getByRole("button", { name: /^Subject/ }));
  fireEvent.click(screen.getByRole("button", { name: /^Subject/ }));
  expect(order()).toEqual(["Science", "Mathematics", "English"]);
  expect(window.location.search).toBe("?sort=subject&dir=desc");

  fireEvent.change(screen.getByLabelText("Search score sheets"), { target: { value: "4b" } });
  expect(screen.getAllByRole("row")).toHaveLength(2);
  expect(screen.getByTestId("sheet-scores:cs-sci:term-1")).toBeInTheDocument();
  expect(window.location.search).toContain("q=4b");

  fireEvent.change(screen.getByLabelText("Search score sheets"), { target: { value: "history" } });
  expect(screen.getByText("No score sheets match “history”")).toBeInTheDocument();
});

it("says there are no score sheets when the sign-in has no Exams access", () => {
  useBundle.mockReturnValue({ data: null, loading: false, error: null });
  offline();
  render(<OfflineScoresPage />);
  expect(screen.getByText("No score sheets are kept on this device")).toBeInTheDocument();
  expect(screen.getByText(/no Exams access/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Offline home" })).toHaveAttribute("href", "/offline");
});

it("says nothing was downloaded yet when nothing was", () => {
  useBundle.mockReturnValue({ data: null, loading: false, error: null });
  offline([], null);
  render(<OfflineScoresPage />);
  expect(screen.getByText(/Nothing has been downloaded yet/)).toBeInTheDocument();
});

it("says no term is running between terms", () => {
  useBundle.mockReturnValue({ data: bundle([], null), loading: false, error: null });
  offline();
  render(<OfflineScoresPage />);
  expect(screen.getByText("No term is running")).toBeInTheDocument();
});

it("says there is nothing to score when no sheet was downloaded for the term", () => {
  useBundle.mockReturnValue({ data: bundle([]), loading: false, error: null });
  offline();
  render(<OfflineScoresPage />);
  expect(screen.getByText("Nothing for you to score in Term 1")).toBeInTheDocument();
});

it("points to the Offline home for changes waiting on sheets no longer downloaded", async () => {
  useBundle.mockReturnValue({ data: bundle(SHEETS), loading: false, error: null });
  offline([summary("cs-old", "pending")]);
  render(<OfflineScoresPage />);
  expect(await screen.findByText(/1 other sheet has changes waiting/)).toBeInTheDocument();
});

it("shows the device's read error", () => {
  useBundle.mockReturnValue({ data: null, loading: false, error: "Couldn't read this device's offline data." });
  offline();
  render(<OfflineScoresPage />);
  expect(screen.getByRole("alert")).toHaveTextContent("Couldn't read this device's offline data.");
});
