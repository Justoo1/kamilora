/**
 * The Year End page against a mocked data layer: the current year and the
 * next one are picked, every class that can be created is ticked and sent,
 * the whole-school promotion sends one move per student (Repeat to the
 * repeat class, Completed with no class, Leave as is left out), the run is
 * refused while a promoting class has no target, and the fee step needs
 * Fees configure.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { YearEndContent, pickYears } from "@/components/school/YearEndContent";
import { buildMoves } from "@/components/school/year-end/PromotionStep";
import * as api from "@/lib/school";
import * as fees from "@/lib/fees";
import type {
  AcademicYear,
  YearEndPromotionClass,
  YearEndPromotionPreview,
} from "@/lib/school";
import { toast } from "@/lib/toast";

const PERMS: Record<string, Set<string>> = {
  school: new Set(["read", "configure"]),
  fees: new Set(["read", "configure"]),
};

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchAcademicYears: jest.fn(),
  fetchYearEndClasses: jest.fn(),
  copyYearEndClasses: jest.fn(),
  fetchYearEndTimetables: jest.fn(),
  copyYearEndTimetables: jest.fn(),
  fetchYearEndPromotion: jest.fn(),
  promoteSchool: jest.fn(),
  setCurrentTerm: jest.fn(),
  setCurrentYear: jest.fn(),
}));
jest.mock("@/lib/fees", () => ({
  ...jest.requireActual("@/lib/fees"),
  fetchYearCopyPreview: jest.fn(),
  copyYearStructures: jest.fn(),
  getSettings: jest.fn(() => Promise.resolve({ currency: "GHS" })),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/school/year-end",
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
  useAppPermissions: (app: string) => ({
    canRead: true,
    canCreate: false,
    canUpdate: false,
    canDelete: false,
    canSeePersonalData: false,
    has: (action: string) => PERMS[app]?.has(action) ?? false,
  }),
}));

const m = (fn: unknown) => fn as jest.Mock;

function year(id: string, name: string, start: string, current = false): AcademicYear {
  return {
    id,
    name,
    start_date: start,
    end_date: `${Number(start.slice(0, 4)) + 1}-07-31`,
    is_current: current,
    state: current ? "active" : "upcoming",
    terms: [
      {
        id: `${id}-t1`,
        name: "Term 1",
        sequence: 1,
        start_date: start,
        end_date: `${start.slice(0, 4)}-12-15`,
        is_current: false,
        state: "upcoming",
      },
    ],
    class_count: 0,
    student_count: 0,
  };
}

const YEARS = [
  year("y27", "2026/27", "2026-09-01"),
  year("y25", "2024/25", "2024-09-01"),
  year("y26", "2025/26", "2025-09-01", true),
];

const student = (id: string, name: string) => ({
  student_id: id,
  student_number: id.toUpperCase(),
  full_name: name,
  gender: null,
});

function promotionClass(over: Partial<YearEndPromotionClass>): YearEndPromotionClass {
  return {
    class_id: "p1a",
    name: "Primary 1A",
    grade_level: "Primary 1",
    grade_sequence: 10,
    next_grade_level: "Primary 2",
    action: "promote",
    target_class_id: "n-p2a",
    repeat_class_id: "n-p1a",
    note: null,
    students: [],
    ...over,
  };
}

const TARGETS = [
  { id: "n-p1a", name: "Primary 1A", grade_level_id: "l1", grade_level: "Primary 1", grade_sequence: 10, programme: null, capacity: null, student_count: 0 },
  { id: "n-p2a", name: "Primary 2A", grade_level_id: "l2", grade_level: "Primary 2", grade_sequence: 20, programme: null, capacity: 2, student_count: 1 },
];

function promotion(classes: YearEndPromotionClass[]): YearEndPromotionPreview {
  return { from_year: "2025/26", to_year: "2026/27", classes, targets: TARGETS };
}

beforeEach(() => {
  jest.clearAllMocks();
  PERMS.school = new Set(["read", "configure"]);
  PERMS.fees = new Set(["read", "configure"]);
  m(api.fetchAcademicYears).mockResolvedValue(YEARS);
  m(api.fetchYearEndClasses).mockResolvedValue({
    from_year: "2025/26",
    to_year: "2026/27",
    classes: [
      { class_id: "p1a", name: "Primary 1A", grade_level: "Primary 1", programme: null, class_teacher: "Efua", room: null, capacity: null, subject_count: 3, student_count: 20, status: "create", reason: null, existing_class_id: null, notes: [] },
      { class_id: "p2a", name: "Primary 2A", grade_level: "Primary 2", programme: null, class_teacher: null, room: null, capacity: 40, subject_count: 2, student_count: 18, status: "create", reason: null, existing_class_id: null, notes: ["Class teacher Gone is inactive: left off."] },
      { class_id: "p3a", name: "Primary 3A", grade_level: "Primary 3", programme: null, class_teacher: null, room: null, capacity: null, subject_count: 0, student_count: 0, status: "exists", reason: "Already copied.", existing_class_id: "x", notes: [] },
    ],
  });
  m(api.copyYearEndClasses).mockResolvedValue({ created: [{ class_id: "n1", name: "Primary 1A" }], skipped: [] });
  m(api.fetchYearEndTimetables).mockResolvedValue({ from_year: "2025/26", to_year: "2026/27", term_id: "y27-t1", term: "Term 1", classes: [] });
  m(api.fetchYearEndPromotion).mockResolvedValue(promotion([]));
  m(api.promoteSchool).mockResolvedValue({ moved: 3, failed: [] });
  m(fees.fetchYearCopyPreview).mockResolvedValue({ from_year: "2025/26", to_year: "2026/27", structures: [] });
});

test("pickYears takes the current year and the first one after it", () => {
  const { from, to, later } = pickYears(YEARS, { from: "", to: "" });
  expect(from?.id).toBe("y26");
  expect(to?.id).toBe("y27");
  expect(later.map((y) => y.id)).toEqual(["y27"]);
  expect(pickYears(YEARS, { from: "y25", to: "" }).to?.id).toBe("y26");
  // A to-year that isn't later than the from-year is ignored.
  expect(pickYears(YEARS, { from: "y26", to: "y25" }).to?.id).toBe("y27");
});

test("step 1 ticks every class it can create and sends them", async () => {
  render(<YearEndContent />);
  const button = await screen.findByRole("button", { name: "Create 2 classes" });
  expect(api.fetchYearEndClasses).toHaveBeenCalledWith({ from_year_id: "y26", to_year_id: "y27" });
  expect(screen.getByText("Class teacher Gone is inactive: left off.")).toBeInTheDocument();
  expect(screen.getByLabelText("Create Primary 3A")).toBeDisabled();

  fireEvent.click(screen.getByLabelText("Create Primary 2A"));
  expect(screen.getByRole("button", { name: "Create 1 class" })).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("Create Primary 2A"));
  fireEvent.click(button);
  fireEvent.click(await screen.findByRole("button", { name: "Create" }));
  await waitFor(() =>
    expect(api.copyYearEndClasses).toHaveBeenCalledWith(
      { from_year_id: "y26", to_year_id: "y27" },
      ["p1a", "p2a"],
    ),
  );
  expect(toast).toHaveBeenCalledWith("1 class created");
  expect(await screen.findByText("Created 1 class")).toBeInTheDocument();
});

test("step 3 sends a move per student and leaves out Leave as is", async () => {
  m(api.fetchYearEndPromotion).mockResolvedValue(
    promotion([
      promotionClass({
        students: [student("a", "Ama Owusu"), student("b", "Kofi Mensah"), student("c", "Esi Adjei")],
      }),
      promotionClass({
        class_id: "p3a",
        name: "Primary 3A",
        grade_level: "Primary 3",
        grade_sequence: 30,
        next_grade_level: null,
        action: "complete",
        target_class_id: null,
        repeat_class_id: null,
        students: [student("d", "Yaw Darko")],
      }),
    ]),
  );
  render(<YearEndContent />);
  await screen.findByRole("button", { name: "Move 4 students on" });
  // Primary 2A has 1 free place and 3 would join.
  expect(
    screen.getAllByText("Primary 2A has 1 free place (capacity 2) and 3 would join.").length,
  ).toBeGreaterThan(0);

  fireEvent.click(screen.getAllByRole("button", { name: "Students (3)" })[0]);
  fireEvent.change(screen.getByLabelText("What happens to Kofi Mensah"), {
    target: { value: "repeat" },
  });
  fireEvent.change(screen.getByLabelText("What happens to Esi Adjei"), {
    target: { value: "leave" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Move 3 students on" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(/1 promoted, 1 repeating, 1 completing the school/)).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "Move on" }));
  await waitFor(() =>
    expect(api.promoteSchool).toHaveBeenCalledWith({ from_year_id: "y26", to_year_id: "y27" }, [
      { student_id: "a", class_id: "p1a", action: "promote", target_class_id: "n-p2a" },
      { student_id: "b", class_id: "p1a", action: "repeat", target_class_id: "n-p1a" },
      { student_id: "d", class_id: "p3a", action: "complete", target_class_id: null },
    ]),
  );
  expect(toast).toHaveBeenCalledWith("3 students moved on");
});

test("step 3 can't run while a promoting class has no target", async () => {
  m(api.fetchYearEndPromotion).mockResolvedValue(
    promotion([
      promotionClass({
        name: "Primary 1B",
        target_class_id: null,
        note: "Pick the Primary 2 class for Primary 1B.",
        students: [student("a", "Ama Owusu")],
      }),
    ]),
  );
  render(<YearEndContent />);
  const button = await screen.findByRole("button", { name: "Move 1 student on" });
  expect(button).toBeDisabled();
  expect(button).toHaveAttribute("title", "Pick the class Primary 1B is promoted to.");
  expect(screen.getByText("Pick the Primary 2 class for Primary 1B.")).toBeInTheDocument();
});

test("buildMoves names a missing repeat class", () => {
  const c = promotionClass({ repeat_class_id: null, students: [student("a", "Ama")] });
  const { moves, problems } = buildMoves([c], {}, { a: "repeat" });
  expect(moves).toEqual([{ student_id: "a", class_id: "p1a", action: "repeat", target_class_id: null }]);
  expect(problems).toEqual(["Pick the class Primary 1A's repeating students join."]);
});

test("the fee step needs Fees configure", async () => {
  render(<YearEndContent />);
  expect(await screen.findByRole("heading", { name: "Fee structures" })).toBeInTheDocument();
  expect(fees.fetchYearCopyPreview).toHaveBeenCalledWith("y26", "y27");
});

test("without Fees configure the fee step is not offered", async () => {
  PERMS.fees = new Set(["read"]);
  render(<YearEndContent />);
  await screen.findByRole("heading", { name: "Next year's classes" });
  expect(screen.queryByRole("heading", { name: "Fee structures" })).not.toBeInTheDocument();
  expect(screen.getByText(/Fees\s+isn.t on, or you can.t configure it/)).toBeInTheDocument();
  expect(fees.fetchYearCopyPreview).not.toHaveBeenCalled();
});

test("step 5 makes next year and its first term current", async () => {
  m(api.setCurrentTerm).mockResolvedValue(YEARS[0]);
  render(<YearEndContent />);
  fireEvent.click(await screen.findByRole("button", { name: "Make 2026/27 current" }));
  fireEvent.click(await screen.findByRole("button", { name: "Make current" }));
  await waitFor(() => expect(api.setCurrentTerm).toHaveBeenCalledWith("y27-t1"));
});

test("a reader without configure is refused", async () => {
  PERMS.school = new Set(["read"]);
  render(<YearEndContent />);
  expect(await screen.findByText("Access denied")).toBeInTheDocument();
  expect(api.fetchAcademicYears).not.toHaveBeenCalled();
});
