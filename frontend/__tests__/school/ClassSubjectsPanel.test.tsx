/**
 * A class's subjects: removing one that has lessons is refused on the
 * `subjects` field, which belongs to no row, so it must show in the panel's
 * banner rather than nowhere.
 */

import { fireEvent, render, screen } from "@/test-utils";
import { ClassSubjectsPanel } from "@/components/school/ClassSubjectsPanel";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/school";
import type { SchoolClass } from "@/lib/school";

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchSubjectOptions: jest.fn(),
  fetchTeacherOptions: jest.fn(),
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
    },
  ],
};

it("shows the timetable refusal in the banner", async () => {
  (api.fetchSubjectOptions as jest.Mock).mockResolvedValue([]);
  (api.fetchTeacherOptions as jest.Mock).mockResolvedValue([]);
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
