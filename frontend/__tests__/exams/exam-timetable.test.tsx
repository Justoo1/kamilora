/**
 * Exam timetables (`/exams/timetables` and `/exams/timetables/[id]`).
 *
 * What a head teacher relies on: the list opens on this year and a new
 * timetable starts on the current term and the exam type; the page shows each
 * day's sittings with their rooms, seats and warnings; a sitting is built from
 * the classes taught the subject (home room and assessment filled in), checked
 * before sending, and a clash comes back under its line; publishing can tell
 * families, and says who is left off a calendar; back to draft needs a reason;
 * only a draft can be deleted; a reader sees no scheduling controls.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ExamTimetableList } from "@/components/exams/ExamTimetableList";
import { ExamTimetablePage, assessmentsMessage, byDay } from "@/components/exams/ExamTimetablePage";
import { lineFor, seatWarnings } from "@/components/exams/SittingDialog";
import { publishSummary } from "@/components/exams/TimetablePublishDialogs";
import type { ExamTimetable, Sitting, SittingClassOption } from "@/lib/exams";

const mockPush = jest.fn();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/exams/timetables/tt-1"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
  useParams: jest.fn(() => ({ id: "tt-1" })),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ settings: { timezone: "UTC" }, formatDate: (s: string) => s, formatDateTime: (s: string) => s }),
}));

let mockPermissions = ["read", "create", "update", "delete", "schedule"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u", email: "e", full_name: "n", is_admin: false, groups: [{ app_name: "exams", permissions: mockPermissions }] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => null }));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), post: jest.fn(), put: jest.fn(), patch: jest.fn(), delete: jest.fn(), getBlob: jest.fn() },
}));

import { ApiError, apiClient } from "@/lib/api-client";
import { toast } from "@/lib/toast";

const get = apiClient.get as jest.Mock;
const post = apiClient.post as jest.Mock;

const HALL = { id: "hall", name: "Hall", seats: 50 };
const ROOM6 = { id: "r6", name: "Room 6", seats: 40 };

function sitting(overrides: Partial<Sitting> = {}): Sitting {
  return {
    id: "s1",
    subject: { id: "sub-math", name: "Mathematics" },
    paper: "Paper 1",
    label: "Mathematics Paper 1",
    date: "2027-03-15",
    start_time: "08:30",
    end_time: "10:00",
    notes: "Bring a ruler.",
    classes: [
      { school_class: { id: "c3a", name: "Primary 3A" }, class_subject_id: "cs1", assessment: { id: "a1", name: "End of term exam" }, room: HALL, students: 32 },
      { school_class: { id: "c3b", name: "Primary 3B" }, class_subject_id: "cs2", assessment: null, room: HALL, students: 30 },
    ],
    invigilators: [{ teacher: { id: "t1", name: "Esi Darko" }, room: null, has_user: true }],
    rooms: [{ room: HALL, classes: ["Primary 3A", "Primary 3B"], students: 62, invigilators: ["Esi Darko"] }],
    warnings: ["Hall seats 50 but 62 students write here.", "Primary 3B has no assessment to mark it under."],
    ...overrides,
  };
}

function timetable(overrides: Partial<ExamTimetable> = {}): ExamTimetable {
  return {
    id: "tt-1",
    name: "End of term examinations",
    term: { id: "term-2", name: "Term 2" },
    academic_year: { id: "y1", name: "2026/2027" },
    start_date: "2027-03-15",
    end_date: "2027-03-26",
    status: "draft",
    assessment_type: { id: "at-exam", name: "End of term exam" },
    sittings: 1,
    classes: 2,
    needs_publish: false,
    published_at: null,
    created_at: "2027-01-10T10:00:00Z",
    updated_at: null,
    notes: null,
    published_by: null,
    sitting_list: [sitting()],
    warnings: 2,
    can_schedule: true,
    portal_on: true,
    ...overrides,
  };
}

const OPTIONS: SittingClassOption[] = [
  {
    class_id: "c3a",
    class_name: "Primary 3A",
    grade_level: "Primary 3",
    class_subject_id: "cs3",
    is_elective: false,
    students: 32,
    home_room_id: "r6",
    assessments: [{ id: "a9", name: "End of term exam", type: { id: "at-exam", name: "End of term exam" } }],
    default_assessment_id: "a9",
  },
  {
    class_id: "c3b",
    class_name: "Primary 3B",
    grade_level: "Primary 3",
    class_subject_id: "cs4",
    is_elective: false,
    students: 30,
    home_room_id: "r6",
    assessments: [],
    default_assessment_id: null,
  },
];

const YEARS = [
  {
    id: "y1",
    name: "2026/2027",
    start_date: "2026-09-07",
    end_date: "2027-07-23",
    is_current: true,
    state: "current",
    class_count: 2,
    student_count: 62,
    terms: [
      { id: "term-1", name: "Term 1", sequence: 1, start_date: "2026-09-07", end_date: "2026-12-18", is_current: false, state: "past" },
      { id: "term-2", name: "Term 2", sequence: 2, start_date: "2027-01-11", end_date: "2027-04-09", is_current: true, state: "current" },
    ],
  },
];

const page = <T,>(items: T[]) => ({ items, total: items.length, page: 1, size: 50, pages: 1 });

let detail: ExamTimetable;

function serve(routes: Record<string, unknown> = {}) {
  const table: Record<string, unknown> = {
    "/exams/exam-timetables/tt-1": () => detail,
    "/exams/exam-timetables/tt-1/class-options": OPTIONS,
    "/exams/exam-timetables": page([timetable({ sitting_list: [] } as Partial<ExamTimetable>)]),
    "/school/academic-years": YEARS,
    "/exams/assessment-types": [
      { id: "at-class", name: "Class test", component: "class_score", sequence: 1, is_active: true, assessment_count: 0 },
      { id: "at-exam", name: "End of term exam", component: "exam", sequence: 2, is_active: true, assessment_count: 0 },
    ],
    "/school/subjects": page([
      { id: "sub-math", name: "Mathematics" },
      { id: "sub-eng", name: "English Language" },
    ]),
    "/school/teachers/options": [
      { id: "t1", name: "Esi Darko" },
      { id: "t2", name: "Kofi Boateng" },
    ],
    "/school/rooms": page([
      { ...HALL, is_active: true, notes: null, used_by: 1, created_at: "", updated_at: null },
      { ...ROOM6, is_active: true, notes: null, used_by: 0, created_at: "", updated_at: null },
    ]),
    ...routes,
  };
  get.mockImplementation((path: string) => {
    const key = path.split("?")[0];
    if (key in table) {
      const v = table[key];
      return Promise.resolve(typeof v === "function" ? (v as () => unknown)() : v);
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
}

/** Open a picker by its label and pick an option. */
async function pick(label: string | RegExp, option: string) {
  fireEvent.click(screen.getByLabelText(label));
  fireEvent.mouseDown(await screen.findByText(option, { selector: "li *, li" }));
}

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read", "create", "update", "delete", "schedule"];
  detail = timetable();
  serve();
});

describe("helpers", () => {
  it("groups sittings by day in order", () => {
    const a = sitting({ id: "a", date: "2027-03-15" });
    const b = sitting({ id: "b", date: "2027-03-16" });
    const c = sitting({ id: "c", date: "2027-03-15", start_time: "11:00" });
    expect(byDay([a, c, b]).map(([d, s]) => [d, s.map((x) => x.id)])).toEqual([
      ["2027-03-15", ["a", "c"]],
      ["2027-03-16", ["b"]],
    ]);
  });

  it("words what creating assessments did", () => {
    expect(assessmentsMessage({ created: 4, linked: 1, skipped: [] })).toBe("Created 4 assessments and linked 1 class.");
    expect(assessmentsMessage({ created: 0, linked: 0, skipped: [] })).toBe("Every class already had its assessment.");
    expect(assessmentsMessage({ created: 0, linked: 0, skipped: ["Primary 6A: the term's reports are published."] })).toBe(
      "No assessment was made.",
    );
  });

  it("words what publishing did", () => {
    expect(publishSummary({ sittings: 12, events_created: 12, invigilators: 9 })).toBe(
      "Published: 12 sittings on 9 invigilators' calendars.",
    );
    expect(publishSummary({ sittings: 1, events_created: 1, invigilators: 1 })).toBe(
      "Published: 1 sitting on 1 invigilator's calendar.",
    );
    expect(publishSummary({ sittings: 2, events_created: 0, invigilators: 0 })).toBe(
      "Published: 2 sittings, on nobody's calendar.",
    );
  });

  it("starts a class line on its home room, if registered, and default assessment", () => {
    expect(lineFor(OPTIONS[0], new Set(["r6"]))).toEqual({ class_id: "c3a", room_id: "r6", assessment_id: "a9" });
    expect(lineFor(OPTIONS[1], new Set(["hall"]))).toEqual({ class_id: "c3b", room_id: "", assessment_id: "" });
  });

  it("warns of a room over its seats", () => {
    const lines = [
      { class_id: "c3a", room_id: "r6", assessment_id: "" },
      { class_id: "c3b", room_id: "r6", assessment_id: "" },
    ];
    expect(seatWarnings(lines, OPTIONS, [HALL, ROOM6])).toEqual(["Room 6 seats 40 but 62 students write here."]);
    expect(seatWarnings(lines.slice(0, 1), OPTIONS, [HALL, ROOM6])).toEqual([]);
  });
});

describe("the list", () => {
  it("opens on this year and creates a timetable on the current term and exam type", async () => {
    post.mockResolvedValue(timetable({ id: "tt-new" }));
    render(<ExamTimetableList />);
    await screen.findByText("End of term examinations");
    expect(get).toHaveBeenCalledWith(expect.stringMatching(/^\/exams\/exam-timetables\?.*academic_year_id=y1/));

    fireEvent.click(screen.getByRole("button", { name: "New exam timetable" }));
    const dialog = screen.getByRole("dialog");
    await within(dialog).findByText("End of term exam");
    expect(within(dialog).getByLabelText(/^First day/)).toHaveAttribute("min", "2027-01-11");
    fireEvent.change(within(dialog).getByLabelText(/^First day/), { target: { value: "2027-03-15" } });
    fireEvent.change(within(dialog).getByLabelText(/^Last day/), { target: { value: "2027-04-20" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(within(dialog).getByText(/^End date must be within Term 2/)).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByLabelText(/^Last day/), { target: { value: "2027-03-26" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/exams/exam-timetables", {
        term_id: "term-2",
        name: "End of term examinations",
        start_date: "2027-03-15",
        end_date: "2027-03-26",
        assessment_type_id: "at-exam",
        notes: null,
      }),
    );
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/exams/timetables/tt-new"));
  });

  it("offers no scheduling to a reader", async () => {
    mockPermissions = ["read"];
    render(<ExamTimetableList />);
    await screen.findByText("End of term examinations");
    expect(screen.queryByRole("button", { name: "New exam timetable" })).toBeNull();
    expect(screen.queryByLabelText("Select End of term examinations")).toBeNull();
  });
});

describe("the timetable page", () => {
  it("shows each day's sittings with rooms, seats and warnings", async () => {
    render(<ExamTimetablePage />);
    const day = await screen.findByTestId("day-2027-03-15");
    expect(within(day).getByRole("heading")).toHaveTextContent("Monday 2027-03-15");
    const row = within(day).getByTestId("sitting-s1");
    expect(row).toHaveTextContent("08:30–10:00");
    expect(row).toHaveTextContent("Mathematics Paper 1");
    expect(row).toHaveTextContent("Bring a ruler.");
    expect(row).toHaveTextContent("62 / 50 seats");
    expect(row).toHaveTextContent("Hall seats 50 but 62 students write here.");
    expect(row).toHaveTextContent("no assessment");
    expect(screen.getByText("2 warnings on the sittings below.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "PDF" })).toBeEnabled();
  });

  it("offers a reader the PDFs but no scheduling", async () => {
    detail = timetable({ can_schedule: false });
    render(<ExamTimetablePage />);
    await screen.findByTestId("sitting-s1");
    expect(screen.getByRole("button", { name: "PDF" })).toBeInTheDocument();
    for (const name of ["Edit", "Add sitting", "Publish", "Delete", "Create missing assessments"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(screen.queryByRole("button", { name: "Edit Mathematics Paper 1" })).toBeNull();
  });

  it("can't publish or print a timetable with no sittings", async () => {
    detail = timetable({ sitting_list: [], sittings: 0, classes: 0, warnings: 0 });
    render(<ExamTimetablePage />);
    expect(await screen.findByText(/^No sittings yet\./)).toBeInTheDocument();
    const publish = screen.getByRole("button", { name: "Publish" });
    expect(publish).toBeDisabled();
    expect(publish).toHaveAttribute("title", "Add the sittings before publishing");
    expect(screen.getByRole("button", { name: "PDF" })).toBeDisabled();
  });

  it("builds a sitting from the classes taught the subject", async () => {
    post.mockResolvedValue(sitting({ id: "s2" }));
    render(<ExamTimetablePage />);
    await screen.findByTestId("sitting-s1");
    fireEvent.click(screen.getByRole("button", { name: "Add sitting" }));
    const dialog = screen.getByRole("dialog");

    // Everything missing at once.
    fireEvent.click(within(dialog).getByRole("button", { name: "Add sitting" }));
    expect(within(dialog).getByText("Subject is required.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    await pick(/^Subject/, "English Language");
    fireEvent.click(await within(dialog).findByRole("button", { name: "Add every class (2)" }));
    expect(within(dialog).getByTestId("class-line-0")).toHaveTextContent("Room 6");
    expect(within(dialog).getByTestId("class-line-0")).toHaveTextContent("End of term exam");
    expect(within(dialog).getByTestId("class-line-1")).toHaveTextContent("30 students");
    // Both classes in Room 6: over its 40 seats, which warns but doesn't stop.
    expect(within(dialog).getByText("Room 6 seats 40 but 62 students write here.")).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "Add an invigilator" }));
    await pick("Invigilator 1", "Kofi Boateng");
    fireEvent.click(within(dialog).getByRole("button", { name: "Add sitting" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/exams/exam-timetables/tt-1/sittings", {
        subject_id: "sub-eng",
        paper: null,
        date: "2027-03-15",
        start_time: "09:00",
        end_time: "11:00",
        notes: null,
        classes: [
          { class_id: "c3a", room_id: "r6", assessment_id: "a9" },
          { class_id: "c3b", room_id: "r6", assessment_id: null },
        ],
        invigilators: [{ teacher_id: "t2", room_id: null }],
      }),
    );
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Sitting added"));
  });

  it("checks the times and puts a clash under its line", async () => {
    const put = apiClient.put as jest.Mock;
    put.mockRejectedValue(
      new ApiError("Invalid", 422, null, {
        fields: { "classes.0.class_id": "Primary 3A writes Science Paper 1 then (08:30–10:00)." },
      }),
    );
    render(<ExamTimetablePage />);
    await screen.findByTestId("sitting-s1");
    fireEvent.click(screen.getByRole("button", { name: "Edit Mathematics Paper 1" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();

    fireEvent.change(within(dialog).getByLabelText(/^Ends/), { target: { value: "08:00" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(within(dialog).getByText("End time must be after Start time.")).toBeInTheDocument();
    expect(put).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByLabelText(/^Ends/), { target: { value: "10:30" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    const line = await within(dialog).findByTestId("class-line-0");
    expect(await within(line).findByText("Primary 3A writes Science Paper 1 then (08:30–10:00).")).toBeInTheDocument();
    expect(put).toHaveBeenCalledWith(
      "/exams/exam-timetables/tt-1/sittings/s1",
      expect.objectContaining({ end_time: "10:30", paper: "Paper 1", notes: "Bring a ruler." }),
    );
  });

  it("publishes, tells the families and lists who is left off a calendar", async () => {
    const published = timetable({ status: "published", published_at: "2027-03-01T10:00:00Z", published_by: "Head" });
    post.mockImplementation(async () => {
      detail = published;
      return {
        timetable: published,
        sittings: 1,
        events_created: 1,
        invigilators: 1,
        skipped: [{ teacher: "Kofi Boateng", reason: "Has no user account." }],
        announcement_id: "ann-1",
        announcement_note: "Families told: posted to the portal for Primary 3A, Primary 3B.",
      };
    });
    render(<ExamTimetablePage />);
    await screen.findByTestId("sitting-s1");
    fireEvent.click(screen.getByRole("button", { name: "Publish" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("2 warnings are still listed");

    fireEvent.click(within(dialog).getByLabelText("Tell families"));
    fireEvent.change(within(dialog).getByLabelText(/^Title/), { target: { value: " " } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Publish" }));
    expect(within(dialog).getByText("Title is required.")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByLabelText(/^Title/), { target: { value: "Exams start on 15 March" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Publish" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        "/exams/exam-timetables/tt-1/publish",
        expect.objectContaining({ announce: true, title: "Exams start on 15 March" }),
      ),
    );
    const outcome = await screen.findByTestId("publish-outcome");
    expect(outcome).toHaveTextContent("Kofi Boateng: Has no user account.");
    expect(outcome).toHaveTextContent("Families told: posted to the portal");
    fireEvent.click(within(outcome).getByRole("button", { name: "Done" }));
    expect(await screen.findByRole("button", { name: "Back to draft" })).toBeInTheDocument();
  });

  it("publishes without telling families unless asked", async () => {
    post.mockResolvedValue({
      timetable: timetable({ status: "published" }),
      sittings: 1,
      events_created: 1,
      invigilators: 1,
      skipped: [],
      announcement_id: null,
      announcement_note: null,
    });
    render(<ExamTimetablePage />);
    await screen.findByTestId("sitting-s1");
    fireEvent.click(screen.getByRole("button", { name: "Publish" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Publish" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/exams/exam-timetables/tt-1/publish", { announce: false }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(toast).toHaveBeenCalledWith("Published: 1 sitting on 1 invigilator's calendar.");
  });

  it("offers no Tell families when the Portal is off", async () => {
    detail = timetable({ portal_on: false });
    render(<ExamTimetablePage />);
    await screen.findByTestId("sitting-s1");
    fireEvent.click(screen.getByRole("button", { name: "Publish" }));
    expect(within(screen.getByRole("dialog")).queryByLabelText("Tell families")).toBeNull();
  });

  it("needs a reason to go back to draft, and can't delete a published timetable", async () => {
    detail = timetable({ status: "published", published_at: "2027-03-01T10:00:00Z", published_by: "Head" });
    post.mockResolvedValue(timetable());
    render(<ExamTimetablePage />);
    await screen.findByTestId("sitting-s1");
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Publish" })).toBeNull();
    expect(screen.getByText("Published by Head on 2027-03-01T10:00:00Z")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Back to draft" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Back to draft" }));
    expect(within(dialog).getByText("Reason is required.")).toBeInTheDocument();
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "Science moved to Friday." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Back to draft" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/exams/exam-timetables/tt-1/to-draft", { reason: "Science moved to Friday." }),
    );
  });

  it("asks to publish again after a change", async () => {
    detail = timetable({ status: "published", needs_publish: true });
    render(<ExamTimetablePage />);
    await screen.findByTestId("sitting-s1");
    expect(screen.getByText("Changed since publishing")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Publish again" })).toBeEnabled();
    expect(screen.getByText(/off the invigilators' calendars until the timetable is published again/)).toBeInTheDocument();
  });

  it("disables Create missing assessments with the reason", async () => {
    detail = timetable({ assessment_type: null });
    render(<ExamTimetablePage />);
    await screen.findByTestId("sitting-s1");
    const button = screen.getByRole("button", { name: "Create missing assessments" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", "Set the timetable's assessment type first (Edit)");
  });

  it("shows the not-found state for a deleted timetable", async () => {
    get.mockRejectedValue(new ApiError("Not found", 404));
    render(<ExamTimetablePage />);
    expect(await screen.findByText(/This exam timetable doesn.t exist or was deleted\./)).toBeInTheDocument();
    expect(screen.queryByTestId("sitting-s1")).toBeNull();
  });
});
