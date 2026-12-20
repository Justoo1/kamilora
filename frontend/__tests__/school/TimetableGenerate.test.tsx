/**
 * Generating a term's timetable against a mocked data layer.
 *
 * - The set-up: its field checks (all at once), the options it sends, and a
 *   failed run's rules carried into the next try.
 * - The check: a blocking problem keeps Generate disabled and says why.
 * - A run waiting or running shows its progress.
 * - A proposal shows the weeks and the report; Accept goes through a
 *   confirmation, and a stale proposal can't be accepted.
 * - The page needs School `configure`.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import {
  DEFAULT_SETUP,
  TimetableGenerateContent,
  setupErrors,
  setupFromRun,
  toOptions,
} from "@/components/school/TimetableGenerateContent";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/school";
import type {
  AcademicYear,
  GenerateCheck,
  Period,
  RunReport,
  TimetableRun,
  TimetableSlot,
} from "@/lib/school";

let PERMS = new Set(["read", "configure"]);

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchAcademicYears: jest.fn(),
  fetchPeriods: jest.fn(),
  fetchGenerateCheck: jest.fn(),
  fetchGenerateRun: jest.fn(),
  startGenerate: jest.fn(),
  acceptGenerate: jest.fn(),
  discardGenerate: jest.fn(),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/school/timetable/generate",
  useSearchParams: () => new URLSearchParams(),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { is_admin: false, groups: [], enabled_apps: null },
    },
  }),
}));
jest.mock("@/context/settings-context", () => {
  const fmt = jest.requireActual("@/lib/format");
  const s = fmt.DEFAULT_SETTINGS;
  return {
    useSettings: () => ({
      settings: s,
      formatDate: (iso: string) => fmt.formatDate(iso, s),
      formatDateTime: (iso: string) => fmt.formatDateTime(iso, s),
    }),
  };
});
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

const m = (fn: unknown) => fn as jest.Mock;

const YEARS: AcademicYear[] = [
  {
    id: "y1",
    name: "2026/27",
    start_date: "2026-09-01",
    end_date: "2027-07-31",
    is_current: true,
    state: "active",
    class_count: 2,
    student_count: 0,
    terms: [
      { id: "term1", name: "Term 1", sequence: 1, start_date: "2026-09-01", end_date: "2026-12-18", is_current: true, state: "active" },
    ],
  },
];

const P1: Period = {
  id: "p1",
  name: "Period 1",
  sequence: 1,
  start_time: "08:00:00",
  end_time: "08:40:00",
  is_break: false,
  is_active: true,
  lesson_count: 0,
};

const TERM = { id: "term1", name: "Term 1", academic_year_id: "y1", academic_year: "2026/27", start_date: "2026-09-01", end_date: "2026-12-18" };

function check(overrides: Partial<GenerateCheck> = {}): GenerateCheck {
  return {
    term: TERM,
    classes: [
      { id: "c1", name: "Primary 3A", lessons: 30, pinned: 2, periods: 35, placed: 0 },
      { id: "c2", name: "Primary 3B", lessons: 30, pinned: 0, periods: 35, placed: 12 },
    ],
    problems: [],
    warnings: [],
    periods_per_day: 7,
    school_days: [0, 1, 2, 3, 4],
    ...overrides,
  };
}

const REPORT: RunReport = {
  lessons_placed: 58,
  pinned_kept: 2,
  doubles_asked: 4,
  doubles_given: 3,
  doubles_short: ["Science in Primary 3B: 1 of 2"],
  subjects_crowded: [],
  uneven_days: ["Primary 3B: 2 to 7 lessons a day (an even week has 5 or 6)"],
  teacher_gaps: 6,
  teacher_gap_days: [],
  class_gaps: 0,
  class_gap_days: [],
  best_possible: false,
};

function lesson(overrides: Partial<TimetableSlot> = {}): TimetableSlot {
  return {
    id: "new-1",
    class_id: "c1",
    class_name: "Primary 3A",
    term_id: "term1",
    weekday: 0,
    weekday_label: "Monday",
    period_id: "p1",
    period_name: "Period 1",
    period_sequence: 1,
    start_time: "08:00:00",
    end_time: "08:40:00",
    class_subject_id: "cs-eng",
    subject_id: "s-eng",
    subject_name: "English",
    subject_code: "ENG",
    teacher_id: "t1",
    teacher_name: "Efua Owusu",
    room: "Room 12",
    pinned: false,
    teacher_unavailable: false,
    ...overrides,
  };
}

function run(overrides: Partial<TimetableRun> = {}): TimetableRun {
  return {
    id: "run1",
    term_id: "term1",
    status: "done",
    classes: [
      { id: "c1", name: "Primary 3A" },
      { id: "c2", name: "Primary 3B" },
    ],
    options: { time_limit: 60, max_per_day: 2, doubles: "high", spread: "normal", teacher_gaps: "low", class_gaps: "off" },
    requested_by: { id: "u1", name: "Ama Mensah" },
    created_at: "2026-12-18T09:00:00Z",
    started_at: "2026-12-18T09:00:01Z",
    finished_at: "2026-12-18T09:01:00Z",
    error: null,
    conflicts: [],
    report: REPORT,
    slots: [lesson(), lesson({ id: "old-1", period_id: "p1", weekday: 1, weekday_label: "Tuesday", subject_name: "Maths", subject_code: "MAT", pinned: true })],
    school_days: [0, 1, 2, 3, 4],
    stale: false,
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  PERMS = new Set(["read", "configure"]);
  m(api.fetchAcademicYears).mockResolvedValue(YEARS);
  m(api.fetchPeriods).mockResolvedValue([P1]);
  m(api.fetchGenerateCheck).mockResolvedValue(check());
  m(api.fetchGenerateRun).mockResolvedValue(null);
});

describe("the set-up as data", () => {
  it("lists every field problem at once", () => {
    const errors = setupErrors({ ...DEFAULT_SETUP, timeLimit: "5", maxPerDay: "abc", classIds: [] }, 3);
    expect(errors).toEqual({
      time_limit: "A whole number of seconds from 30 to 300.",
      max_per_day: "A whole number from 1 to 10.",
      class_ids: "Pick at least one class.",
    });
    expect(setupErrors(DEFAULT_SETUP, 0)).toEqual({ class_ids: "This year has no classes." });
    expect(setupErrors(DEFAULT_SETUP, 2)).toEqual({});
  });

  it("sends every class when none was picked, and the rules as chosen", () => {
    expect(toOptions({ ...DEFAULT_SETUP, doubles: "high" }, ["c1", "c2"], false)).toEqual({
      class_ids: ["c1", "c2"],
      time_limit: 60,
      max_per_day: 2,
      doubles: "high",
      spread: "normal",
      even_days: "normal",
      teacher_gaps: "normal",
      class_gaps: "normal",
      replace: false,
    });
  });

  it("starts the next try from a failed run's rules", () => {
    const s = setupFromRun(run({ status: "failed", classes: [{ id: "c2", name: "Primary 3B" }] }));
    expect(s).toEqual({
      classIds: ["c2"],
      timeLimit: "60",
      maxPerDay: "2",
      doubles: "high",
      spread: "normal",
      even_days: "normal",
      teacher_gaps: "low",
      class_gaps: "off",
    });
    expect(setupFromRun(null)).toBe(DEFAULT_SETUP);
  });
});

describe("set-up", () => {
  it("generates for the chosen classes with the rules set", async () => {
    m(api.startGenerate).mockResolvedValue(
      run({ status: "queued", started_at: null, report: null, slots: [], classes: [{ id: "c1", name: "Primary 3A" }] }),
    );
    render(<TimetableGenerateContent />);

    expect(await screen.findByText("Primary 3A")).toBeInTheDocument();
    expect(screen.getByText("2 pins")).toBeInTheDocument();
    expect(screen.getByText("12 placed now")).toBeInTheDocument();
    expect(screen.getByText("Nothing stops a run.")).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Generate for Primary 3B"));
    fireEvent.change(screen.getByLabelText("Most lessons of one subject in a day"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("Double periods where asked"), { target: { value: "high" } });
    fireEvent.change(screen.getByLabelText("A class's lessons spread evenly over its days"), {
      target: { value: "low" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() => expect(api.startGenerate).toHaveBeenCalledTimes(1));
    expect(m(api.startGenerate).mock.calls[0]).toEqual([
      "term1",
      expect.objectContaining({
        class_ids: ["c1"],
        max_per_day: 3,
        doubles: "high",
        even_days: "low",
        replace: false,
      }),
    ]);
    expect(await screen.findByRole("status")).toHaveTextContent("Waiting to start: 1 class");
  });

  it("shows every set-up problem at once and sends nothing", async () => {
    render(<TimetableGenerateContent />);
    await screen.findByText("Primary 3A");
    fireEvent.change(screen.getByLabelText("Most lessons of one subject in a day"), { target: { value: "0" } });
    fireEvent.change(screen.getByLabelText("Time allowed (seconds)"), { target: { value: "900" } });
    fireEvent.click(screen.getByRole("button", { name: "Generate" }));
    expect(screen.getByText("A whole number from 1 to 10.")).toBeInTheDocument();
    expect(screen.getByText("A whole number of seconds from 30 to 300.")).toBeInTheDocument();
    expect(api.startGenerate).not.toHaveBeenCalled();
  });

  it("keeps Generate off while a problem blocks the run", async () => {
    m(api.fetchGenerateCheck).mockResolvedValue(
      check({
        problems: [{ message: "Primary 3A has 38 lessons but 35 periods.", blocking: true, class_id: "c1", teacher_id: null }],
        warnings: [{ message: "Primary 3B's French has no teacher.", blocking: false, class_id: "c2", teacher_id: null }],
      }),
    );
    render(<TimetableGenerateContent />);
    expect(await screen.findByText("Primary 3A has 38 lessons but 35 periods.")).toBeInTheDocument();
    expect(screen.getByText("Primary 3B's French has no teacher.")).toBeInTheDocument();
    const generate = screen.getByRole("button", { name: "Generate" });
    expect(generate).toBeDisabled();
    expect(generate).toHaveAttribute("title", "Fix the problems listed first.");
  });

  it("picking no class says why Generate is off", async () => {
    render(<TimetableGenerateContent />);
    await screen.findByText("Primary 3A");
    fireEvent.click(screen.getByRole("button", { name: "None" }));
    const generate = screen.getByRole("button", { name: "Generate" });
    expect(generate).toBeDisabled();
    expect(generate).toHaveAttribute("title", "Pick at least one class.");
  });

  it("shows a refusal from the server in the banner", async () => {
    m(api.startGenerate).mockRejectedValue(
      new ApiError("Fix these first: Primary 3A has 38 lessons but 35 periods.", 422, "not_ready", {
        problems: [{ message: "Primary 3A has 38 lessons but 35 periods.", blocking: true, class_id: "c1", teacher_id: null }],
      }),
    );
    render(<TimetableGenerateContent />);
    await screen.findByText("Primary 3A");
    fireEvent.click(screen.getByRole("button", { name: "Generate" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Fix these first");
  });

  it("after a failed run shows the clashing rules and tries again as a replacement", async () => {
    m(api.fetchGenerateRun).mockResolvedValue(
      run({
        status: "failed",
        error: "No timetable fits these rules together.",
        conflicts: ["Efua Owusu's unavailable times", "at most 2 English lessons a day in Primary 3A"],
        classes: [{ id: "c1", name: "Primary 3A" }],
        report: null,
        slots: [],
      }),
    );
    m(api.startGenerate).mockResolvedValue(run({ status: "queued", report: null, slots: [] }));
    render(<TimetableGenerateContent />);

    const alert = await screen.findByText("No timetable fits these rules together.");
    expect(alert).toBeInTheDocument();
    expect(screen.getByText("Efua Owusu's unavailable times")).toBeInTheDocument();
    await screen.findByText("Primary 3A");
    expect(screen.getByLabelText("Generate for Primary 3A")).toBeChecked();
    expect(screen.getByLabelText("Generate for Primary 3B")).not.toBeChecked();

    fireEvent.click(screen.getByRole("button", { name: "Generate" }));
    await waitFor(() => expect(api.startGenerate).toHaveBeenCalledTimes(1));
    expect(m(api.startGenerate).mock.calls[0][1]).toEqual(
      expect.objectContaining({ class_ids: ["c1"], doubles: "high", class_gaps: "off", replace: true }),
    );
  });
});

it("shows a running run's progress and can stop it", async () => {
  m(api.fetchGenerateRun).mockResolvedValue(run({ status: "running", report: null, slots: [] }));
  m(api.discardGenerate).mockResolvedValue(undefined);
  render(<TimetableGenerateContent />);
  expect(await screen.findByRole("status")).toHaveTextContent("2 classes");
  fireEvent.click(screen.getByRole("button", { name: "Stop and discard" }));
  const dialog = await screen.findByRole("dialog", { name: "Stop and discard this run?" });
  fireEvent.click(within(dialog).getByRole("button", { name: "Discard" }));
  await waitFor(() => expect(api.discardGenerate).toHaveBeenCalledWith("term1"));
});

describe("the proposal", () => {
  it("shows the week and the report, and accepts after confirming", async () => {
    m(api.fetchGenerateRun).mockResolvedValue(run());
    m(api.acceptGenerate).mockResolvedValue({
      classes: [
        { class_id: "c1", class_name: "Primary 3A", lessons: 30, reason: null },
        { class_id: "c2", class_name: "Primary 3B", lessons: 28, reason: null },
      ],
      needs_publish: true,
    });
    render(<TimetableGenerateContent />);

    expect(await screen.findByText("English")).toBeInTheDocument();
    expect(screen.getByText("Maths")).toBeInTheDocument();
    expect(screen.getByText("3 of 4")).toBeInTheDocument();
    expect(screen.getByText("Science in Primary 3B: 1 of 2")).toBeInTheDocument();
    expect(screen.getAllByText("Classes with uneven days")).toHaveLength(2);
    expect(
      screen.getByText("Primary 3B: 2 to 7 lessons a day (an even week has 5 or 6)"),
    ).toBeInTheDocument();
    expect(screen.getByText("The best found in the time allowed.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Accept" }));
    const dialog = await screen.findByRole("dialog", { name: "Accept the generated timetable?" });
    expect(api.acceptGenerate).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Accept" }));

    await waitFor(() => expect(api.acceptGenerate).toHaveBeenCalledWith("term1", "run1"));
    expect(await screen.findByText(/Accepted: 58 lessons placed in 2 classes/)).toBeInTheDocument();
    expect(screen.getByText(/publish it again from the timetable page/)).toBeInTheDocument();
  });

  it("a stale proposal can't be accepted and says why", async () => {
    m(api.fetchGenerateRun).mockResolvedValue(run({ stale: true }));
    render(<TimetableGenerateContent />);
    expect(await screen.findByText(/changed since this was generated, so it can.t be accepted/)).toBeInTheDocument();
    const accept = screen.getByRole("button", { name: "Accept" });
    expect(accept).toBeDisabled();
    expect(accept).toHaveAttribute("title", expect.stringContaining("generate again"));
  });

  it("shows a refused accept inside the confirmation", async () => {
    m(api.fetchGenerateRun).mockResolvedValue(run());
    m(api.acceptGenerate).mockRejectedValue(
      new ApiError("The timetable changed since this was generated. Generate again.", 409, "timetable_changed"),
    );
    render(<TimetableGenerateContent />);
    fireEvent.click(await screen.findByRole("button", { name: "Accept" }));
    const dialog = await screen.findByRole("dialog", { name: "Accept the generated timetable?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    expect(await within(dialog).findByText(/changed since this was generated/)).toBeInTheDocument();
  });
});

it("needs School configure", async () => {
  PERMS = new Set(["read"]);
  render(<TimetableGenerateContent />);
  expect(await screen.findByText("Access denied")).toBeInTheDocument();
  expect(api.fetchGenerateCheck).not.toHaveBeenCalled();
});
