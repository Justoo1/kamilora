/**
 * @jest-environment node
 */
import {
  addDays,
  dayProblem,
  fmtDay,
  registerWindow,
  rosterOn,
  todayIn,
  weekdayOf,
  windowProblem,
} from "@/lib/offline/roster";
import type { AttendanceBundle, OfflineStudent, SchoolBundle } from "@/lib/offline/types";

function student(id: string, first: string, last: string): OfflineStudent {
  return {
    id,
    student_number: id.toUpperCase(),
    first_name: first,
    last_name: last,
    full_name: `${first} ${last}`,
    gender: null,
    date_of_birth: null,
    status: "active",
    phone: null,
    email: null,
    address: null,
    medical_notes: null,
    guardians: [],
  };
}

const SCHOOL: SchoolBundle = {
  generated_at: "2026-01-15T08:00:00Z",
  today: "2026-01-15",
  time_zone: "Africa/Accra",
  scope: "all",
  year: { id: "y", name: "2025/26", start_date: "2025-09-01", end_date: "2026-07-31" },
  terms: [
    { id: "t1", name: "Term 1", start_date: "2025-09-01", end_date: "2025-12-15" },
    { id: "t2", name: "Term 2", start_date: "2026-01-05", end_date: "2026-04-01" },
  ],
  school_days: [0, 1, 2, 3, 4],
  closures: [{ name: "Founders' Day", start_date: "2026-01-07", end_date: "2026-01-07" }],
  periods: [],
  classes: [],
  enrollments: [
    { class_id: "a", student_id: "kofi", enrolled_on: "2025-09-01", ended_on: null },
    // Moved to B on 12 Jan: in A before, in B from that day.
    { class_id: "a", student_id: "esi", enrolled_on: "2025-09-01", ended_on: "2026-01-12" },
    { class_id: "b", student_id: "esi", enrolled_on: "2026-01-12", ended_on: null },
    { class_id: "a", student_id: "abena", enrolled_on: "2026-01-13", ended_on: null },
    { class_id: "a", student_id: "ama", enrolled_on: "2025-09-01", ended_on: null },
  ],
  students: [
    student("kofi", "Kofi", "Mensah"),
    student("esi", "Esi", "Adjei"),
    student("abena", "Abena", "Darko"),
    student("ama", "ama", "mensah"),
  ],
  timetable: [],
};

const ATTENDANCE: AttendanceBundle = {
  generated_at: "2026-01-15T08:00:00Z",
  today: "2026-01-15",
  days_back: 14,
  days_ahead: 14,
  can_create: true,
  can_update: true,
  class_ids: ["a", "b"],
  registers: [],
};

const names = (day: string, cls = "a") => rosterOn(SCHOOL, cls, day).map((s) => s.full_name);

it("lists the class on the day, by surname then first name, ignoring case", () => {
  expect(names("2026-01-09")).toEqual(["Esi Adjei", "ama mensah", "Kofi Mensah"]);
  expect(names("2026-01-12")).toEqual(["ama mensah", "Kofi Mensah"]);
  expect(names("2026-01-13")).toEqual(["Abena Darko", "ama mensah", "Kofi Mensah"]);
  expect(names("2026-01-12", "b")).toEqual(["Esi Adjei"]);
});

it("refuses the days the server refuses, in its words", () => {
  const today = "2026-01-15";
  expect(dayProblem(SCHOOL, "2026-01-16", today)).toBe("16 Jan 2026 is in the future.");
  expect(dayProblem(SCHOOL, "2025-12-20", today)).toBe("20 Dec 2025 is not in a term of 2025/26.");
  expect(dayProblem(SCHOOL, "2026-01-10", today)).toBe("Saturday is not a school day.");
  expect(dayProblem(SCHOOL, "2026-01-07", today)).toBe(
    "7 Jan 2026 is a school closure: Founders' Day.",
  );
  expect(dayProblem(SCHOOL, "2026-01-14", today)).toBeNull();
});

it("dates", () => {
  expect(weekdayOf("2026-01-12")).toBe(0);
  expect(weekdayOf("2026-01-18")).toBe(6);
  expect(addDays("2026-01-31", 1)).toBe("2026-02-01");
  expect(fmtDay("2026-03-05")).toBe("5 Mar 2026");
  // 23:30 in Accra (UTC) is still the 14th; in Nairobi (UTC+3) it is the 15th.
  const late = new Date("2026-01-14T23:30:00Z");
  expect(todayIn("Africa/Accra", late)).toBe("2026-01-14");
  expect(todayIn("Africa/Nairobi", late)).toBe("2026-01-15");
});

it("the days a device can take registers for", () => {
  const w = registerWindow(SCHOOL, ATTENDANCE, "2026-01-20");
  expect(w).toEqual({ from: "2026-01-01", to: "2026-01-20", needsSyncSince: null });
  expect(windowProblem(w, "2025-12-31")).toBe("Registers before 1 Jan 2026 aren't kept on this device.");
  expect(windowProblem(w, "2026-01-21")).toBe("21 Jan 2026 is in the future.");
  expect(windowProblem(w, "2026-01-19")).toBeNull();

  const stale = registerWindow(SCHOOL, ATTENDANCE, "2026-02-02");
  expect(stale.to).toBe("2026-01-29");
  expect(stale.needsSyncSince).toBe("2026-01-15");
  expect(windowProblem(stale, "2026-02-02")).toBe(
    "This device last downloaded registers on 15 Jan 2026. Connect and sync before taking registers for later days.",
  );
  // Pages pass the company's date format.
  expect(windowProblem(stale, "2026-02-02", (d) => `<${d}>`)).toContain("on <2026-01-15>.");
  expect(windowProblem(w, "2026-01-21", (d) => `<${d}>`)).toBe("<2026-01-21> is in the future.");
});
