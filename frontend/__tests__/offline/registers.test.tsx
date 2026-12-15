/**
 * The offline Registers page (`/offline/registers?date=`): the downloaded
 * classes for a day and where each register stands, read from the device.
 *
 * jsdom has no IndexedDB or WebCrypto, so the device's bundles and queue
 * are mocked at the hooks that read them.
 */

import { render, screen, within } from "@/test-utils";
import OfflineRegistersPage from "@/app/(dashboard)/offline/registers/page";
import type { AttendanceBundle, OfflineStudent, SchoolBundle } from "@/lib/offline/types";

const mockSearchParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/offline/registers"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
  }),
}));

// The gate (set up / unlocked) has its own tests; here the device is open.
jest.mock("@/components/offline/OfflineGate", () => ({
  OfflineGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

let mockToday = "2026-01-15";
jest.mock("@/lib/offline/roster", () => ({
  ...jest.requireActual("@/lib/offline/roster"),
  todayIn: () => mockToday,
}));

type Loaded = { data: unknown; loading: boolean; error: string | null };
const mockBundles: Record<string, Loaded> = {};
jest.mock("@/lib/offline/use-bundle", () => ({
  useOfflineBundle: (name: string) => mockBundles[name],
  useOutboxEntry: () => ({ data: null, loading: false, error: null }),
}));

let mockOutbox: { id: string; kind: string; state: string; classId: string; className: string; date: string; updatedAt: string }[] = [];
jest.mock("@/lib/offline/use-offline", () => ({
  useOfflineState: () => ({ ready: true, supported: true, unlocked: true, outbox: mockOutbox }),
}));

function student(id: string, first: string, last: string): OfflineStudent {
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
  };
}

const SCHOOL: SchoolBundle = {
  generated_at: "2026-01-15T08:00:00Z",
  today: "2026-01-15",
  time_zone: "Africa/Accra",
  scope: "all",
  year: { id: "y", name: "2025/26", start_date: "2025-09-01", end_date: "2026-07-31" },
  terms: [
    { id: "t1", name: "Term 1", start_date: "2025-09-01", end_date: "2025-12-18" },
    { id: "t2", name: "Term 2", start_date: "2026-01-05", end_date: "2026-04-01" },
  ],
  school_days: [0, 1, 2, 3, 4],
  closures: [{ name: "Founders' Day", start_date: "2026-01-07", end_date: "2026-01-07" }],
  periods: [],
  classes: [
    { id: "b", name: "Basic 2B", grade_level: "Basic 2", class_teacher: null, room: null, mine: false },
    { id: "a", name: "Basic 2A", grade_level: "Basic 2", class_teacher: null, room: null, mine: false },
    { id: "m", name: "Basic 3M", grade_level: "Basic 3", class_teacher: null, room: null, mine: true },
    // Downloaded with the School data but not with the registers.
    { id: "x", name: "Basic 9X", grade_level: "Basic 9", class_teacher: null, room: null, mine: false },
  ],
  enrollments: [
    { class_id: "a", student_id: "kofi", enrolled_on: "2025-09-01", ended_on: null },
    // Moved from 2A to 2B on 12 Jan.
    { class_id: "a", student_id: "esi", enrolled_on: "2025-09-01", ended_on: "2026-01-12" },
    { class_id: "b", student_id: "esi", enrolled_on: "2026-01-12", ended_on: null },
    { class_id: "a", student_id: "ama", enrolled_on: "2025-09-01", ended_on: null },
  ],
  students: [student("kofi", "Kofi", "Mensah"), student("esi", "Esi", "Adjei"), student("ama", "Ama", "Owusu")],
  timetable: [],
};

function attendance(overrides: Partial<AttendanceBundle> = {}): AttendanceBundle {
  return {
    generated_at: "2026-01-15T08:00:00Z",
    today: "2026-01-15",
    days_back: 14,
    days_ahead: 14,
    can_create: true,
    can_update: true,
    class_ids: ["a", "b", "m"],
    registers: [
      {
        id: "r1",
        class_id: "a",
        date: "2026-01-14",
        updated_at: "2026-01-14T08:00:00Z",
        notes: null,
        taken_by: "Akua Boateng",
        taken_at: "2026-01-14T08:00:00Z",
        lines: [
          { student_id: "kofi", status: "present", minutes_late: null, reason: null },
          { student_id: "ama", status: "absent", minutes_late: null, reason: "Sick" },
        ],
      },
    ],
    ...overrides,
  };
}

function serve(att: AttendanceBundle | null = attendance(), school: SchoolBundle | null = SCHOOL) {
  mockBundles.school = { data: school, loading: false, error: null };
  mockBundles.attendance = { data: att, loading: false, error: null };
}

const row = (id: string) => within(screen.getByTestId(`class-${id}`));

beforeEach(() => {
  mockToday = "2026-01-15";
  mockOutbox = [];
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  serve();
});

it("lists the classes downloaded with their registers, mine first", () => {
  render(<OfflineRegistersPage />);
  const names = screen
    .getAllByTestId(/^class-/)
    .map((r) => r.querySelector("td span span")?.textContent);
  expect(names).toEqual(["Basic 3M", "Basic 2A", "Basic 2B"]);
  expect(row("m").getByText("Mine")).toBeInTheDocument();
  expect(screen.queryByText("Basic 9X")).not.toBeInTheDocument();
});

it("picks the device's today by default, within the days this device keeps", () => {
  render(<OfflineRegistersPage />);
  const day = screen.getByLabelText("Date");
  expect(day).toHaveValue("2026-01-15");
  expect(day).toHaveAttribute("min", "2026-01-01");
  expect(day).toHaveAttribute("max", "2026-01-15");
  expect(screen.getByText(/Thursday, 2026-01-15/)).toBeInTheDocument();
});

it("shows each class's register for the day: taken, saved on the device, needing attention, not taken", () => {
  mockSearchParams.set("date", "2026-01-14");
  mockOutbox = [
    {
      id: "register:b:2026-01-14",
      kind: "register",
      state: "pending",
      classId: "b",
      className: "Basic 2B",
      date: "2026-01-14",
      updatedAt: "2026-01-14T09:00:00Z",
    },
    {
      id: "register:m:2026-01-14",
      kind: "register",
      state: "conflict",
      classId: "m",
      className: "Basic 3M",
      date: "2026-01-14",
      updatedAt: "2026-01-14T09:00:00Z",
    },
  ];
  render(<OfflineRegistersPage />);

  expect(row("a").getByText("Taken")).toBeInTheDocument();
  expect(row("a").getByText(/1 present, 1 absent, 0 late, 0 excused/)).toBeInTheDocument();
  expect(row("a").getByRole("link", { name: "Correct the register of Basic 2A" })).toHaveAttribute(
    "href",
    "/offline/registers/take?class=a&date=2026-01-14",
  );

  expect(row("b").getByText("Saved on this device")).toBeInTheDocument();
  expect(row("b").getByText(/Waiting to sync/)).toBeInTheDocument();
  expect(row("b").getByRole("link", { name: "Open the register of Basic 2B" })).toBeInTheDocument();

  expect(row("m").getByText("Needs attention")).toBeInTheDocument();
  expect(row("m").getByText("Changed by someone else")).toBeInTheDocument();
  expect(row("m").getByRole("link", { name: "Settle the register of Basic 3M" })).toBeInTheDocument();
});

it("counts the class on the day picked, after a student moved", () => {
  mockSearchParams.set("date", "2026-01-09");
  const { unmount } = render(<OfflineRegistersPage />);
  // Esi was in 2A until 12 Jan.
  expect(screen.getByTestId("class-a").querySelectorAll("td")[2]).toHaveTextContent("3");
  expect(screen.getByTestId("class-b").querySelectorAll("td")[2]).toHaveTextContent("0");
  expect(row("a").getByText("Not taken")).toBeInTheDocument();
  unmount();

  mockSearchParams.set("date", "2026-01-13");
  render(<OfflineRegistersPage />);
  expect(screen.getByTestId("class-a").querySelectorAll("td")[2]).toHaveTextContent("2");
  expect(screen.getByTestId("class-b").querySelectorAll("td")[2]).toHaveTextContent("1");
  expect(row("b").getByRole("link", { name: "Take the register of Basic 2B" })).toBeInTheDocument();
});

it.each([
  ["2026-01-10", "Saturday is not a school day."],
  ["2026-01-07", "2026-01-07 is a school closure: Founders' Day."],
  ["2025-12-17", "Registers before 2026-01-01 aren't kept on this device."],
])("says why no register can be taken on %s", (day, why) => {
  mockSearchParams.set("date", day);
  render(<OfflineRegistersPage />);
  expect(screen.getByTestId("day-problem")).toHaveTextContent(why);
  // The register can still be opened to look at, not taken.
  expect(row("a").getByRole("link", { name: "View the register of Basic 2A" })).toBeInTheDocument();
});

it("asks for a sync once the download no longer covers today", () => {
  mockToday = "2026-02-10";
  render(<OfflineRegistersPage />);
  expect(screen.getByTestId("day-problem")).toHaveTextContent(
    "This device last downloaded registers on 2026-01-15. Connect and sync before taking registers for later days.",
  );
});

it("says what the person may do without create or update access", () => {
  serve(attendance({ can_create: false, can_update: false }));
  mockSearchParams.set("date", "2026-01-14");
  render(<OfflineRegistersPage />);
  expect(screen.getByText("You can view registers here but not take or correct them.")).toBeInTheDocument();
  expect(row("a").getByRole("link", { name: "View the register of Basic 2A" })).toBeInTheDocument();
  expect(row("b").getByRole("link", { name: "View the register of Basic 2B" })).toBeInTheDocument();
});

it("lists registers saved on this device for other days", () => {
  mockOutbox = [
    {
      id: "register:a:2026-01-12",
      kind: "register",
      state: "roster_changed",
      classId: "a",
      className: "Basic 2A",
      date: "2026-01-12",
      updatedAt: "2026-01-12T09:00:00Z",
    },
  ];
  render(<OfflineRegistersPage />);
  const section = screen.getByRole("heading", { name: "Saved on this device for other days (1)" })
    .parentElement!;
  expect(within(section).getByText("Class has changed")).toBeInTheDocument();
  expect(within(section).getByRole("link", { name: /Open the register of Basic 2A/ })).toHaveAttribute(
    "href",
    "/offline/registers/take?class=a&date=2026-01-12",
  );
});

it("says so when registers weren't downloaded (no Attendance access)", () => {
  serve(null);
  render(<OfflineRegistersPage />);
  expect(screen.getByText("Registers weren't downloaded to this device")).toBeInTheDocument();
  expect(screen.queryByLabelText("Date")).not.toBeInTheDocument();
});

it("says so when nothing was downloaded", () => {
  serve(null, null);
  render(<OfflineRegistersPage />);
  expect(screen.getByText("Nothing has been downloaded to this device yet")).toBeInTheDocument();
});
