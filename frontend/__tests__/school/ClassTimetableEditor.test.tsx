/**
 * The class timetable editor, against a mocked save.
 *
 * Two things are pinned: the PUT leaves `teacher_id`/`room` out when a cell
 * keeps its default and sends `null` when the user cleared one (the API
 * reads those differently), and a server message keyed by row index lands
 * in the cell that row came from, with only what no cell owns in the banner.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import {
  TimetableGridEditor,
  buildPayload,
  cellsFromSlots,
  placeErrors,
} from "@/components/school/ClassTimetableEditor";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/school";
import type { AcademicYear, Period, SchoolClass, Timetable, TimetableSlot } from "@/lib/school";

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  saveClassTimetable: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/school/classes/c1/timetable",
  useSearchParams: () => new URLSearchParams(),
}));

const saveClassTimetable = api.saveClassTimetable as jest.Mock;

const P1: Period = {
  id: "p1",
  name: "Period 1",
  sequence: 1,
  start_time: "08:00:00",
  end_time: "08:40:00",
  is_break: false,
  is_active: true,
  lesson_count: 1,
};
const BREAK: Period = { ...P1, id: "pb", name: "Break", sequence: 2, start_time: "08:40:00", end_time: "09:00:00", is_break: true, lesson_count: 0 };
const P2: Period = { ...P1, id: "p2", name: "Period 2", sequence: 3, start_time: "09:00:00", end_time: "09:40:00", lesson_count: 0 };

const cls: SchoolClass = {
  id: "c1",
  name: "Primary 3A",
  academic_year: { id: "y1", name: "2026/27" },
  academic_year_is_current: true,
  grade_level: { id: "g3", name: "Primary 3" },
  programme: null,
  class_teacher: null,
  capacity: null,
  room: "Room 12",
  student_count: 0,
  subjects: [
    {
      id: "cs-eng",
      subject: { id: "s-eng", name: "English" },
      subject_code: "ENG",
      is_core: true,
      teacher: { id: "t-efua", name: "Efua Owusu" },
      periods_per_week: 5,
      double_periods: 0,
      room: null,
    },
    {
      id: "cs-mat",
      subject: { id: "s-mat", name: "Maths" },
      subject_code: "MAT",
      is_core: true,
      teacher: { id: "t-kofi", name: "Kofi Mensah" },
      periods_per_week: 5,
      double_periods: 0,
      room: null,
    },
  ],
};

const year: AcademicYear = {
  id: "y1",
  name: "2026/27",
  start_date: "2026-09-01",
  end_date: "2027-07-31",
  is_current: true,
  state: "active",
  class_count: 1,
  student_count: 0,
  terms: [
    { id: "term1", name: "Term 1", sequence: 1, start_date: "2026-09-01", end_date: "2026-12-18", is_current: true, state: "active" },
  ],
};

function slot(overrides: Partial<TimetableSlot>): TimetableSlot {
  return {
    id: "slot-1",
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
    teacher_id: "t-efua",
    teacher_name: "Efua Owusu",
    room: "Room 12",
    pinned: false,
    teacher_unavailable: false,
    ...overrides,
  };
}

function timetable(slots: TimetableSlot[], overrides: Partial<Timetable> = {}): Timetable {
  return {
    term: { id: "term1", name: "Term 1", academic_year_id: "y1", academic_year: "2026/27", start_date: "2026-09-01", end_date: "2026-12-18" },
    title: "Primary 3A",
    school_days: [0, 1],
    slots,
    summary: [],
    calendar_published: false,
    calendar_needs_publish: false,
    calendar_published_at: null,
    teacher_id: null,
    closures: [],
    ...overrides,
  };
}

function renderEditor(slots: TimetableSlot[] = [slot({})], overrides: Partial<Timetable> = {}) {
  return render(
    <TimetableGridEditor
      schoolClass={cls}
      year={year}
      termId="term1"
      periods={[P1, BREAK, P2]}
      teachers={[
        { id: "t-efua", name: "Efua Owusu" },
        { id: "t-kofi", name: "Kofi Mensah" },
      ]}
      timetable={timetable(slots, overrides)}
      onTermChange={jest.fn()}
    />,
  );
}

/** Open a cell's picker by its label and choose an option. */
async function pick(label: string, option: string) {
  fireEvent.click(screen.getByLabelText(label));
  const items = await screen.findAllByText(option, { selector: "[data-floating-list] li span" });
  fireEvent.mouseDown(items[0]);
}

beforeEach(() => {
  jest.clearAllMocks();
});

describe("payload: omit vs null", () => {
  it("leaves teacher and room out when a saved lesson keeps its defaults", () => {
    const cells = cellsFromSlots([slot({})], cls);
    const { rows } = buildPayload(cells, [0, 1], [P1, P2]);
    expect(rows).toEqual([
      { weekday: 0, period_id: "p1", class_subject_id: "cs-eng", pinned: false },
    ]);
    expect("teacher_id" in rows[0]).toBe(false);
    expect("room" in rows[0]).toBe(false);
  });

  it("keeps an explicit none and a changed room from a saved lesson", () => {
    const cells = cellsFromSlots([slot({ teacher_id: null, teacher_name: null, room: "Lab" })], cls);
    const { rows } = buildPayload(cells, [0, 1], [P1, P2]);
    expect(rows).toEqual([
      {
        weekday: 0,
        period_id: "p1",
        class_subject_id: "cs-eng",
        pinned: false,
        teacher_id: null,
        room: "Lab",
      },
    ]);
  });

  it("sends null for a teacher cleared to — and nothing for a new cell's defaults", async () => {
    saveClassTimetable.mockResolvedValue(timetable([slot({})]));
    renderEditor();

    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();

    await pick("Monday Period 1: teacher", "—");
    await pick("Tuesday Period 1: subject", "Maths (MAT)");
    // A room typed then put back to the class's room is the default again.
    const room = screen.getByLabelText("Tuesday Period 1: room");
    expect(room).toHaveValue("Room 12");
    fireEvent.change(room, { target: { value: "Lab" } });
    fireEvent.change(room, { target: { value: "Room 12" } });

    expect(save).toBeEnabled();
    fireEvent.click(save);

    await waitFor(() => expect(saveClassTimetable).toHaveBeenCalledTimes(1));
    const [classId, termId, rows] = saveClassTimetable.mock.calls[0];
    expect(classId).toBe("c1");
    expect(termId).toBe("term1");
    expect(rows).toEqual([
      { weekday: 0, period_id: "p1", class_subject_id: "cs-eng", pinned: false, teacher_id: null },
      { weekday: 1, period_id: "p1", class_subject_id: "cs-mat", pinned: false },
    ]);
    expect("room" in rows[0]).toBe(false);
    expect("teacher_id" in rows[1]).toBe(false);
    expect("room" in rows[1]).toBe(false);
  });
});

describe("errors by row", () => {
  it("maps row indexes to cells and leaves the rest for the banner", () => {
    const placed = placeErrors(
      { "1.teacher_id": "Busy.", "0.room": "Taken.", term_id: "Wrong year.", "7.room": "Gone." },
      ["0:p1", "1:p2"],
    );
    expect(placed.cells).toEqual({ "1:p2|teacher_id": "Busy.", "0:p1|room": "Taken." });
    expect(placed.rest).toEqual(["Wrong year.", "Gone."]);
  });

  it("shows a row's message in the cell it came from, not in the banner", async () => {
    saveClassTimetable.mockRejectedValue(
      new ApiError("Tuesday Period 1: Kofi Mensah already teaches Primary 3B then.", 422, "validation_error", {
        fields: { "1.teacher_id": "Kofi Mensah already teaches Primary 3B then." },
      }),
    );
    const { container } = renderEditor();

    await pick("Tuesday Period 1: subject", "Maths (MAT)");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    const message = await screen.findByText("Kofi Mensah already teaches Primary 3B then.");
    const tuesdayP1 = container.querySelector('[data-cell="1:p1"]') as HTMLElement;
    expect(tuesdayP1).toContainElement(message);
    const mondayP1 = container.querySelector('[data-cell="0:p1"]') as HTMLElement;
    expect(within(mondayP1).queryByText(/already teaches/)).toBeNull();

    // The banner points at the cells instead of repeating the message.
    const banner = screen.getByRole("alert");
    expect(banner).toHaveTextContent("1 problem to fix in the marked cell");
    expect(banner).not.toHaveTextContent("already teaches");

    // Changing the teacher clears that cell's message.
    await pick("Tuesday Period 1: teacher", "Efua Owusu");
    expect(screen.queryByText("Kofi Mensah already teaches Primary 3B then.")).toBeNull();
  });

  it("puts a message no cell owns in the banner", async () => {
    saveClassTimetable.mockRejectedValue(
      new ApiError("Term 1 isn't in 2026/27.", 422, "validation_error", {
        fields: { term_id: "Term 1 isn't in 2026/27." },
      }),
    );
    renderEditor();
    await pick("Tuesday Period 1: subject", "Maths (MAT)");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Term 1 isn't in 2026/27.");
  });
});

it("draws a break as one shaded row with no cells to fill", () => {
  const { container } = renderEditor();
  expect(container.querySelector('[data-cell="0:pb"]')).toBeNull();
  expect(screen.queryByLabelText("Monday Break: subject")).toBeNull();
});

describe("Calendar out of date", () => {
  it("says nothing while the Calendar matches the lessons", () => {
    renderEditor([slot({})], { calendar_published: true });
    expect(screen.queryByText(/Calendar needs publishing again/)).not.toBeInTheDocument();
  });

  it("says so from the server's record, not from this browser", () => {
    renderEditor([slot({})], {
      calendar_published: true,
      calendar_needs_publish: true,
      calendar_published_at: "2026-11-02T08:00:00Z",
    });
    expect(screen.getByText(/Calendar needs publishing again/)).toBeInTheDocument();
  });

  it("says so after a save the server reports as changing a published term", async () => {
    saveClassTimetable.mockResolvedValue(
      timetable([slot({ room: "Lab" })], { calendar_published: true, calendar_needs_publish: true }),
    );
    renderEditor([slot({})], { calendar_published: true });
    expect(screen.queryByText(/Calendar needs publishing again/)).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Monday Period 1: room"), { target: { value: "Lab" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/Calendar needs publishing again/)).toBeInTheDocument();
  });
});

describe("pins and rooms", () => {
  it("keeps a saved pin and sends a pin the user sets", async () => {
    saveClassTimetable.mockResolvedValue(timetable([slot({ pinned: true })]));
    renderEditor([slot({ pinned: true })]);

    const mondayPin = screen.getByRole("button", { name: "Unpin Monday Period 1" });
    expect(mondayPin).toHaveAttribute("aria-pressed", "true");

    await pick("Tuesday Period 1: subject", "Maths (MAT)");
    const tuesdayPin = screen.getByRole("button", { name: "Pin Tuesday Period 1" });
    expect(tuesdayPin).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(tuesdayPin);
    expect(screen.getByRole("button", { name: "Unpin Tuesday Period 1" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveClassTimetable).toHaveBeenCalledTimes(1));
    expect(saveClassTimetable.mock.calls[0][2]).toEqual([
      { weekday: 0, period_id: "p1", class_subject_id: "cs-eng", pinned: true },
      { weekday: 1, period_id: "p1", class_subject_id: "cs-mat", pinned: true },
    ]);
  });

  it("only a pin change makes the grid dirty and saves it", async () => {
    saveClassTimetable.mockResolvedValue(timetable([slot({})]));
    renderEditor();
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Pin Monday Period 1" }));
    expect(save).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Unpin Monday Period 1" }));
    expect(save).toBeDisabled();
  });

  it("uses the subject's own room as a new lesson's default", () => {
    const withLab = {
      ...cls,
      subjects: cls.subjects.map((s) => (s.id === "cs-mat" ? { ...s, room: "Maths Lab" } : s)),
    };
    // A saved Maths lesson in its subject's room keeps the default (no room sent).
    const cells = cellsFromSlots(
      [slot({ class_subject_id: "cs-mat", subject_name: "Maths", room: "Maths Lab" })],
      withLab,
    );
    const { rows } = buildPayload(cells, [0, 1], [P1, P2]);
    expect("room" in rows[0]).toBe(false);
    // The class's room is not the default for that subject.
    const other = cellsFromSlots(
      [slot({ class_subject_id: "cs-mat", subject_name: "Maths", room: "Room 12" })],
      withLab,
    );
    expect(buildPayload(other, [0, 1], [P1, P2]).rows[0].room).toBe("Room 12");
  });

  it("warns when a saved lesson's teacher can't teach then", () => {
    renderEditor([slot({ teacher_unavailable: true })]);
    expect(screen.getByText(/The teacher can.t teach then\./)).toBeInTheDocument();
  });
});
