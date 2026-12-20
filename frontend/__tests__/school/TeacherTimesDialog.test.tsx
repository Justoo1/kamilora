/**
 * A teacher's teaching times against a mocked data layer: the week shows the
 * school days by teaching periods (breaks and inactive periods left out), a
 * ticked cell or a whole day is sent as the full list, Save waits for a
 * change, a server message shows in the dialog, and a reader sees the grid
 * without being able to change it.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { TeacherTimesDialog, keysToTimes, timesToKeys } from "@/components/school/TeacherTimesDialog";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/school";
import type { Period, TeacherTimes } from "@/lib/school";
import { toast } from "@/lib/toast";

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchPeriods: jest.fn(),
  fetchSchoolProfile: jest.fn(),
  fetchTeacherTimes: jest.fn(),
  saveTeacherTimes: jest.fn(),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/school/teachers",
  useSearchParams: () => new URLSearchParams(),
}));

const m = (fn: unknown) => fn as jest.Mock;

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
const BREAK: Period = { ...P1, id: "pb", name: "Break", sequence: 2, is_break: true };
const P2: Period = { ...P1, id: "p2", name: "Period 2", sequence: 3, start_time: "09:00:00", end_time: "09:40:00" };
const OLD: Period = { ...P1, id: "px", name: "Old period", sequence: 4, is_active: false };

const teacher = { id: "t1", name: "Efua Owusu" };

function times(overrides: Partial<TeacherTimes> = {}): TeacherTimes {
  return { teacher, unavailable: [], lessons_then: [], ...overrides };
}

beforeEach(() => {
  jest.clearAllMocks();
  m(api.fetchPeriods).mockResolvedValue([P2, BREAK, P1, OLD]);
  m(api.fetchSchoolProfile).mockResolvedValue({
    school_type: null,
    school_code: null,
    motto: null,
    region: null,
    district: null,
    established_year: null,
    school_days: [0, 1],
  });
});

it("turns times into keys and back, in order", () => {
  const keys = timesToKeys([
    { weekday: 1, period_id: "p1" },
    { weekday: 0, period_id: "p2" },
  ]);
  expect(keys).toEqual(["0:p2", "1:p1"]);
  expect(keysToTimes(new Set(["1:p1", "0:p2"]))).toEqual([
    { weekday: 0, period_id: "p2" },
    { weekday: 1, period_id: "p1" },
  ]);
});

it("shows school days by teaching periods, with the saved times ticked", async () => {
  m(api.fetchTeacherTimes).mockResolvedValue(
    times({ unavailable: [{ weekday: 1, period_id: "p2" }] }),
  );
  render(<TeacherTimesDialog teacher={teacher} canEdit onClose={jest.fn()} />);

  expect(await screen.findByLabelText("Can't teach Tuesday Period 2")).toBeChecked();
  expect(screen.getByLabelText("Can't teach Monday Period 1")).not.toBeChecked();
  expect(screen.queryByLabelText(/Break/)).toBeNull();
  expect(screen.queryByLabelText(/Old period/)).toBeNull();
  expect(screen.queryByLabelText(/Wednesday/)).toBeNull();
  expect(screen.getByText("1 period ticked off.")).toBeInTheDocument();
});

it("saves the whole list after a change, and only then", async () => {
  const onClose = jest.fn();
  m(api.fetchTeacherTimes).mockResolvedValue(times());
  m(api.saveTeacherTimes).mockImplementation((_id, unavailable) =>
    Promise.resolve(times({ unavailable })),
  );
  render(<TeacherTimesDialog teacher={teacher} canEdit onClose={onClose} />);

  const save = await screen.findByRole("button", { name: "Save" });
  expect(save).toBeDisabled();

  // A whole day, then one period back on.
  fireEvent.click(await screen.findByRole("button", { name: "Monday" }));
  expect(screen.getByLabelText("Can't teach Monday Period 1")).toBeChecked();
  expect(screen.getByLabelText("Can't teach Monday Period 2")).toBeChecked();
  fireEvent.click(screen.getByLabelText("Can't teach Monday Period 2"));
  fireEvent.click(screen.getByLabelText("Can't teach Tuesday Period 2"));
  expect(save).toBeEnabled();

  fireEvent.click(save);
  await waitFor(() => expect(api.saveTeacherTimes).toHaveBeenCalledTimes(1));
  expect(m(api.saveTeacherTimes).mock.calls[0]).toEqual([
    "t1",
    [
      { weekday: 0, period_id: "p1" },
      { weekday: 1, period_id: "p2" },
    ],
  ]);
  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect(toast).toHaveBeenCalledWith("Teaching times saved");
});

it("ticking a change back leaves nothing to save", async () => {
  m(api.fetchTeacherTimes).mockResolvedValue(times());
  render(<TeacherTimesDialog teacher={teacher} canEdit onClose={jest.fn()} />);
  const box = await screen.findByLabelText("Can't teach Monday Period 1");
  fireEvent.click(box);
  expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  fireEvent.click(box);
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
});

it("shows the server's message inside the dialog", async () => {
  m(api.fetchTeacherTimes).mockResolvedValue(times());
  m(api.saveTeacherTimes).mockRejectedValue(
    new ApiError("Period 2 is a break.", 422, "validation_error", {
      fields: { "unavailable.0.period_id": "Period 2 is a break." },
    }),
  );
  render(<TeacherTimesDialog teacher={teacher} canEdit onClose={jest.fn()} />);
  fireEvent.click(await screen.findByLabelText("Can't teach Monday Period 2"));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Period 2 is a break.");
});

it("lists this term's lessons already at those times", async () => {
  m(api.fetchTeacherTimes).mockResolvedValue(
    times({
      unavailable: [{ weekday: 0, period_id: "p1" }],
      lessons_then: ["Monday Period 1: Maths, Primary 3A"],
    }),
  );
  render(<TeacherTimesDialog teacher={teacher} canEdit onClose={jest.fn()} />);
  expect(await screen.findByText("Monday Period 1: Maths, Primary 3A")).toBeInTheDocument();
});

it("a reader sees the times and can't change them", async () => {
  m(api.fetchTeacherTimes).mockResolvedValue(
    times({ unavailable: [{ weekday: 0, period_id: "p1" }] }),
  );
  render(<TeacherTimesDialog teacher={teacher} canEdit={false} onClose={jest.fn()} />);
  const box = await screen.findByLabelText("Can't teach Monday Period 1");
  expect(box).toBeChecked();
  expect(box).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Monday" })).toBeNull();
  expect(screen.getByText("Close", { selector: "button" })).toBeInTheDocument();
});
