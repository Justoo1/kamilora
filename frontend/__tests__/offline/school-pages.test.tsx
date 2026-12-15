/**
 * The School pages kept on the device, read-only: the student list
 * (`/offline/students`), a student (`/offline/students/view?id=`) and a
 * class (`/offline/classes/view?id=`).
 */

import { fireEvent, render, screen, within } from "@/test-utils";
import OfflineClassViewPage from "@/app/(dashboard)/offline/classes/view/page";
import OfflineStudentViewPage from "@/app/(dashboard)/offline/students/view/page";
import OfflineStudentsPage from "@/app/(dashboard)/offline/students/page";
import type { AttendanceBundle, OfflineStudent, SchoolBundle } from "@/lib/offline/types";

let mockSearchParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/offline/students"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => `D:${iso}`,
    formatDateTime: (iso: string) => iso,
  }),
}));

jest.mock("@/components/offline/OfflineGate", () => ({
  OfflineGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

jest.mock("@/lib/offline/roster", () => ({
  ...jest.requireActual("@/lib/offline/roster"),
  // A Wednesday in Term 2.
  todayIn: () => "2026-01-14",
}));

type Loaded = { data: unknown; loading: boolean; error: string | null };
const mockBundles: Record<string, Loaded> = {};
jest.mock("@/lib/offline/use-bundle", () => ({
  useOfflineBundle: (name: string) => mockBundles[name],
  useOutboxEntry: () => ({ data: null, loading: false, error: null }),
}));

function student(id: string, first: string, last: string, extra: Partial<OfflineStudent> = {}): OfflineStudent {
  return {
    id,
    student_number: `STU-${id.toUpperCase()}`,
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
    ...extra,
  };
}

const SCHOOL: SchoolBundle = {
  generated_at: "2026-01-14T07:00:00Z",
  today: "2026-01-14",
  time_zone: "Africa/Accra",
  scope: "all",
  year: { id: "y", name: "2025/26", start_date: "2025-09-01", end_date: "2026-07-31" },
  terms: [
    { id: "t1", name: "Term 1", start_date: "2025-09-01", end_date: "2025-12-18" },
    { id: "t2", name: "Term 2", start_date: "2026-01-05", end_date: "2026-04-01" },
  ],
  school_days: [0, 1, 2, 3, 4],
  closures: [],
  periods: [
    { id: "p2", name: "Break", sequence: 2, start_time: "09:00:00", end_time: "09:20:00", is_break: true },
    { id: "p1", name: "Period 1", sequence: 1, start_time: "08:00:00", end_time: "09:00:00", is_break: false },
  ],
  classes: [
    { id: "a", name: "Basic 2A", grade_level: "Basic 2", class_teacher: "Akua Boateng", room: "Room 4", mine: true },
    { id: "b", name: "Basic 2B", grade_level: "Basic 2", class_teacher: null, room: null, mine: false },
  ],
  enrollments: [
    { class_id: "a", student_id: "kofi", enrolled_on: "2025-09-01", ended_on: null },
    // Moved from 2A to 2B on 12 Jan: in 2B today.
    { class_id: "a", student_id: "esi", enrolled_on: "2025-09-01", ended_on: "2026-01-12" },
    { class_id: "b", student_id: "esi", enrolled_on: "2026-01-12", ended_on: null },
    { class_id: "a", student_id: "ama", enrolled_on: "2025-09-01", ended_on: null },
  ],
  students: [
    student("kofi", "Kofi", "Mensah", {
      gender: "male",
      date_of_birth: "2017-03-02",
      address: "12 Palm Street, Accra",
      medical_notes: "Asthma: inhaler in bag.",
      guardians: [
        {
          name: "Kwame Mensah",
          relationship: "father",
          is_primary: false,
          is_emergency_contact: true,
          phone: null,
          mobile: "024 111 2222",
          email: null,
        },
        {
          name: "Efua Mensah",
          relationship: "mother",
          is_primary: true,
          is_emergency_contact: false,
          phone: "030 222 3333",
          mobile: null,
          email: "efua@example.com",
        },
      ],
    }),
    student("esi", "Esi", "Adjei", { gender: "female" }),
    student("ama", "Ama", "Owusu", { gender: "female", status: "withdrawn" }),
    student("pct", "Yaw", "Ofori%"),
  ],
  timetable: [
    { class_id: "a", term_id: "t2", weekday: 0, period_id: "p1", subject: "Mathematics", teacher: "Akua Boateng", room: "Room 4" },
    { class_id: "a", term_id: "t2", weekday: 2, period_id: "p1", subject: "English", teacher: null, room: null },
    // Another term and another class: not on this class's grid today.
    { class_id: "a", term_id: "t1", weekday: 1, period_id: "p1", subject: "History", teacher: null, room: null },
    { class_id: "b", term_id: "t2", weekday: 1, period_id: "p1", subject: "Science", teacher: null, room: null },
  ],
};

const ATTENDANCE: AttendanceBundle = {
  generated_at: "2026-01-14T07:00:00Z",
  today: "2026-01-14",
  days_back: 14,
  days_ahead: 14,
  can_create: true,
  can_update: true,
  class_ids: ["a"],
  registers: [],
};

function serve(school: SchoolBundle | null = SCHOOL, attendance: AttendanceBundle | null = ATTENDANCE) {
  mockBundles.school = { data: school, loading: false, error: null };
  mockBundles.attendance = { data: attendance, loading: false, error: null };
}

const listed = () =>
  screen.getAllByTestId(/^student-/).map((r) => r.querySelectorAll("td")[1].textContent);

beforeEach(() => {
  mockSearchParams = new URLSearchParams();
  window.history.replaceState(null, "", "/offline/students");
  serve();
});

describe("the student list", () => {
  it("lists everyone by surname, with today's class, and no bulk actions on device data", () => {
    render(<OfflineStudentsPage />);
    expect(listed()).toEqual(["Adjei, Esi", "Mensah, Kofi", "Ofori%, Yaw", "Owusu, Ama"]);
    const esi = within(screen.getByTestId("student-esi"));
    expect(esi.getByRole("link", { name: "Basic 2B" })).toHaveAttribute("href", "/offline/classes/view?id=b");
    expect(esi.getByRole("link", { name: "Adjei, Esi" })).toHaveAttribute("href", "/offline/students/view?id=esi");
    expect(within(screen.getByTestId("student-ama")).getByText("Withdrawn")).toBeInTheDocument();
    expect(within(screen.getByTestId("student-kofi")).getByText("Efua Mensah")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("searches by name or student number, taking % literally, and puts the search in the URL", () => {
    render(<OfflineStudentsPage />);
    const search = screen.getByLabelText("Search students");
    fireEvent.change(search, { target: { value: "mensah" } });
    expect(listed()).toEqual(["Mensah, Kofi"]);
    expect(window.location.search).toContain("q=mensah");

    fireEvent.change(search, { target: { value: "stu-es" } });
    expect(listed()).toEqual(["Adjei, Esi"]);

    fireEvent.change(search, { target: { value: "%" } });
    expect(listed()).toEqual(["Ofori%, Yaw"]);

    fireEvent.change(search, { target: { value: "nobody" } });
    expect(screen.getByText("No students match these filters.")).toBeInTheDocument();
  });

  it("filters by the class a student is in today", () => {
    mockSearchParams = new URLSearchParams("class_id=a");
    const { unmount } = render(<OfflineStudentsPage />);
    expect(listed()).toEqual(["Mensah, Kofi", "Owusu, Ama"]);
    unmount();

    mockSearchParams = new URLSearchParams();
    window.history.replaceState(null, "", "/offline/students");
    render(<OfflineStudentsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Filter by class" }));
    fireEvent.mouseDown(screen.getByText("Basic 2B", { selector: "li span" }));
    expect(listed()).toEqual(["Adjei, Esi"]);
    expect(window.location.search).toContain("class_id=b");
  });

  it("sorts by a heading, ascending then descending", () => {
    render(<OfflineStudentsPage />);
    const heading = screen.getByRole("button", { name: /Student no\./ });
    fireEvent.click(heading);
    // STU-AMA, STU-ESI, STU-KOFI, STU-PCT.
    expect(listed()).toEqual(["Owusu, Ama", "Adjei, Esi", "Mensah, Kofi", "Ofori%, Yaw"]);
    expect(screen.getByRole("columnheader", { name: /Student no\./ })).toHaveAttribute("aria-sort", "ascending");
    expect(window.location.search).toContain("sort=student_number");

    fireEvent.click(screen.getByRole("button", { name: /Student no\./ }));
    expect(listed()[0]).toBe("Ofori%, Yaw");
    expect(screen.getByRole("columnheader", { name: /Student no\./ })).toHaveAttribute("aria-sort", "descending");

    fireEvent.click(screen.getByRole("button", { name: /^Class/ }));
    expect(listed()).toEqual(["Mensah, Kofi", "Owusu, Ama", "Adjei, Esi", "Ofori%, Yaw"]);
  });

  it("pages the list on the device", () => {
    const many = Array.from({ length: 30 }, (_, i) =>
      student(`s${String(i).padStart(2, "0")}`, "Pupil", `Name${String(i).padStart(2, "0")}`),
    );
    serve({ ...SCHOOL, students: many });
    render(<OfflineStudentsPage />);
    expect(screen.getAllByTestId(/^student-/)).toHaveLength(25);
    expect(screen.getByText("1–25 of 30")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getAllByTestId(/^student-/)).toHaveLength(5);
    expect(listed()[0]).toBe("Name25, Pupil");
    expect(window.location.search).toContain("page=2");
  });

  it("says so when nothing was downloaded", () => {
    serve(null);
    render(<OfflineStudentsPage />);
    expect(screen.getByText("Nothing has been downloaded to this device yet")).toBeInTheDocument();
  });
});

describe("a student", () => {
  it("shows the profile, today's class, guardians to call or write, and medical notes", () => {
    mockSearchParams = new URLSearchParams("id=kofi");
    render(<OfflineStudentViewPage />);
    expect(screen.getByRole("heading", { name: "Kofi Mensah" })).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("Asthma: inhaler in bag.");
    expect(screen.getByRole("link", { name: "Basic 2A" })).toHaveAttribute("href", "/offline/classes/view?id=a");
    expect(screen.getByText("D:2017-03-02")).toBeInTheDocument();
    expect(screen.getByText("12 Palm Street, Accra")).toBeInTheDocument();
    expect(screen.getByText("Male")).toBeInTheDocument();

    expect(screen.getByRole("link", { name: "024 111 2222" })).toHaveAttribute("href", "tel:0241112222");
    expect(screen.getByRole("link", { name: "030 222 3333" })).toHaveAttribute("href", "tel:0302223333");
    expect(screen.getByRole("link", { name: "efua@example.com" })).toHaveAttribute("href", "mailto:efua@example.com");

    const rows = screen.getAllByRole("row").slice(1);
    // Primary guardian first.
    expect(within(rows[0]).getByText("Efua Mensah")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Primary")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Mother")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Emergency contact")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Father")).toBeInTheDocument();
  });

  it("shows the class a moved student is in today", () => {
    mockSearchParams = new URLSearchParams("id=esi");
    render(<OfflineStudentViewPage />);
    expect(screen.getByRole("link", { name: "Basic 2B" })).toBeInTheDocument();
    expect(screen.getByText("No guardian was downloaded for this student.")).toBeInTheDocument();
  });

  it("shows a student this device doesn't have as not found", () => {
    mockSearchParams = new URLSearchParams("id=nobody");
    render(<OfflineStudentViewPage />);
    expect(document.body).toHaveTextContent(/This student ?doesn.t exist or was deleted\./);
    expect(screen.getByRole("link", { name: "Back to Students" })).toHaveAttribute("href", "/offline/students");
  });
});

describe("a class", () => {
  it("shows the teacher, room, today's students, a way to take today's register and this term's timetable", () => {
    mockSearchParams = new URLSearchParams("id=a");
    render(<OfflineClassViewPage />);
    expect(screen.getByRole("heading", { name: "Basic 2A" })).toBeInTheDocument();
    expect(screen.getAllByText("Akua Boateng").length).toBeGreaterThan(0);
    expect(screen.getByText("Room 4", { selector: "dd" })).toBeInTheDocument();
    expect(screen.getByText("Basic 2", { selector: "dd" })).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "Students today (2)" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Mensah, Kofi" })).toHaveAttribute("href", "/offline/students/view?id=kofi");
    // Esi moved to 2B on 12 Jan.
    expect(screen.queryByText("Adjei, Esi")).not.toBeInTheDocument();

    expect(screen.getByRole("link", { name: "Take register" })).toHaveAttribute(
      "href",
      "/offline/registers/take?class=a&date=2026-01-14",
    );

    expect(screen.getByText("Term 2")).toBeInTheDocument();
    expect(within(screen.getByTestId("lesson-0-p1")).getByText("Mathematics")).toBeInTheDocument();
    expect(within(screen.getByTestId("lesson-2-p1")).getByText("English")).toBeInTheDocument();
    expect(screen.queryByText("History")).not.toBeInTheDocument();
    expect(screen.queryByText("Science")).not.toBeInTheDocument();
    // Periods in order; the break is a full-width row.
    const periods = screen.getAllByRole("rowheader").map((h) => h.querySelector("span")?.textContent);
    expect(periods).toEqual(["Period 1", "Break"]);
  });

  it("explains why there is no register link when registers weren't downloaded", () => {
    mockSearchParams = new URLSearchParams("id=b");
    render(<OfflineClassViewPage />);
    expect(screen.queryByRole("link", { name: "Take register" })).not.toBeInTheDocument();
    expect(screen.getByTestId("register-note")).toHaveTextContent(
      "Registers for Basic 2B weren't downloaded to this device.",
    );
    expect(within(screen.getByTestId("lesson-1-p1")).getByText("Science")).toBeInTheDocument();
    expect(screen.getByText("No teacher")).toBeInTheDocument();
  });

  it("says when today isn't in a term", () => {
    mockSearchParams = new URLSearchParams("id=a");
    serve({ ...SCHOOL, terms: [SCHOOL.terms[0]] });
    render(<OfflineClassViewPage />);
    expect(screen.getByText("Today isn't in a term, so there is no timetable to show.")).toBeInTheDocument();
  });

  it("shows a class this device doesn't have as not found", () => {
    mockSearchParams = new URLSearchParams("id=nope");
    render(<OfflineClassViewPage />);
    expect(document.body).toHaveTextContent(/This class ?doesn.t exist or was deleted\./);
  });
});
