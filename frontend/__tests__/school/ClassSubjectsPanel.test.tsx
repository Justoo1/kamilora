/**
 * A class's subjects: removing one that has lessons is refused on the
 * `subjects` field, which belongs to no row, so it must show in the panel's
 * banner rather than nowhere.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { ClassSubjectsPanel } from "@/components/school/ClassSubjectsPanel";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/school";
import type { SchoolClass } from "@/lib/school";

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchSubjectOptions: jest.fn(),
  fetchTeacherOptions: jest.fn(),
  fetchRoomOptions: jest.fn(),
  setClassSubjects: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/school/classes/c1",
  useSearchParams: () => new URLSearchParams(),
}));
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: true,
    canCreate: true,
    canUpdate: true,
    canDelete: false,
    canSeePersonalData: false,
    has: () => true,
  }),
}));

const cls: SchoolClass = {
  id: "c1",
  name: "Primary 3A",
  academic_year: { id: "y1", name: "2026/27" },
  academic_year_is_current: true,
  grade_level: { id: "g3", name: "Primary 3" },
  programme: null,
  class_teacher: null,
  capacity: null,
  room: null,
  student_count: 0,
  subjects: [
    {
      id: "cs-eng",
      subject: { id: "s-eng", name: "English" },
      subject_code: "ENG",
      is_core: true,
      teacher: null,
      periods_per_week: 5,
      double_periods: 0,
      room: null,
    },
  ],
};

beforeEach(() => {
  jest.clearAllMocks();
  (api.fetchSubjectOptions as jest.Mock).mockResolvedValue([]);
  (api.fetchTeacherOptions as jest.Mock).mockResolvedValue([]);
  (api.fetchRoomOptions as jest.Mock).mockResolvedValue([]);
});

it("shows the timetable refusal in the banner", async () => {
  const message =
    "English is on the timetable in 2 periods and can't be removed. Take it off the timetable first.";
  (api.setClassSubjects as jest.Mock).mockRejectedValue(
    new ApiError(message, 409, "conflict", { fields: { subjects: message } }),
  );

  render(<ClassSubjectsPanel schoolClass={cls} />);
  fireEvent.click(screen.getByRole("button", { name: "Remove subject" }));
  fireEvent.click(screen.getByRole("button", { name: "Save subjects" }));

  expect(await screen.findByText(message)).toBeInTheDocument();
});

describe("double periods and rooms", () => {
  it("refuses more doubles than the periods allow, under the field", async () => {
    render(<ClassSubjectsPanel schoolClass={cls} />);
    fireEvent.change(screen.getByLabelText("Double periods"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Save subjects" }));
    expect(
      await screen.findByText("5 periods a week make at most 2 double periods."),
    ).toBeInTheDocument();
    expect(api.setClassSubjects).not.toHaveBeenCalled();
  });

  it("refuses doubles with no periods per week", async () => {
    render(<ClassSubjectsPanel schoolClass={cls} />);
    fireEvent.change(screen.getByLabelText("Periods per week"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Double periods"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "Save subjects" }));
    expect(await screen.findByText("Set the periods per week first.")).toBeInTheDocument();
    expect(api.setClassSubjects).not.toHaveBeenCalled();
  });

  it("sends the doubles and the subject's room", async () => {
    (api.setClassSubjects as jest.Mock).mockResolvedValue({
      ...cls,
      subjects: [{ ...cls.subjects[0], double_periods: 2, room: "Library" }],
    });
    render(<ClassSubjectsPanel schoolClass={cls} />);
    fireEvent.change(screen.getByLabelText("Double periods"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Room"), { target: { value: "Library" } });
    fireEvent.click(screen.getByRole("button", { name: "Save subjects" }));

    await waitFor(() => expect(api.setClassSubjects).toHaveBeenCalledTimes(1));
    const rows = (api.setClassSubjects as jest.Mock).mock.calls[0][1];
    expect(rows).toEqual([
      expect.objectContaining({ subject_id: "s-eng", double_periods: 2, room: "Library" }),
    ]);
  });
});
