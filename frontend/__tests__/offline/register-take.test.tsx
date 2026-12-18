/**
 * Taking a register on the device (`/offline/registers/take?class=&date=`)
 * and settling one the server sent back.
 *
 * What a teacher relies on: the roster is the class on that day; marks start
 * from what the device holds; the same rules as online are checked before
 * anything is kept; what is kept carries the register the device started
 * from; and a register sent back is settled here, student by student.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import OfflineTakeRegisterPage from "@/app/(dashboard)/offline/registers/take/page";
import type { Sheet, SheetLine } from "@/lib/attendance";
import type { AttendanceBundle, OfflineStudent, RegisterChange, SchoolBundle } from "@/lib/offline/types";

const mockSearchParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/offline/registers/take"),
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

jest.mock("@/components/offline/OfflineGate", () => ({
  OfflineGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

jest.mock("@/lib/offline/roster", () => ({
  ...jest.requireActual("@/lib/offline/roster"),
  todayIn: () => "2026-01-15",
}));

type Loaded = { data: unknown; loading: boolean; error: string | null };
const mockBundles: Record<string, Loaded> = {};
let mockEntry: Loaded = { data: null, loading: false, error: null };
const mockEntryIds: (string | null)[] = [];
jest.mock("@/lib/offline/use-bundle", () => ({
  useOfflineBundle: (name: string) => mockBundles[name],
  useOutboxEntry: (id: string | null) => {
    mockEntryIds.push(id);
    return mockEntry;
  },
}));

jest.mock("@/lib/offline/outbox", () => ({
  ...jest.requireActual("@/lib/offline/outbox"),
  saveRegister: jest.fn(() => Promise.resolve({})),
  resolveRegister: jest.fn(() => Promise.resolve({})),
  discardEntry: jest.fn(() => Promise.resolve()),
}));

jest.mock("@/lib/offline/store", () => ({
  readBundle: jest.fn(),
  saveBundle: jest.fn(() => Promise.resolve(0)),
}));

jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

import { discardEntry, resolveRegister, saveRegister } from "@/lib/offline/outbox";
import { readBundle, saveBundle } from "@/lib/offline/store";
import { toast } from "@/lib/toast";

const save = saveRegister as jest.Mock;
const resolve = resolveRegister as jest.Mock;
const discard = discardEntry as jest.Mock;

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
  terms: [{ id: "t2", name: "Term 2", start_date: "2026-01-05", end_date: "2026-04-01" }],
  school_days: [0, 1, 2, 3, 4],
  closures: [],
  periods: [],
  classes: [
    { id: "a", name: "Basic 2A", grade_level: "Basic 2", class_teacher: null, room: null, mine: true },
    { id: "b", name: "Basic 2B", grade_level: "Basic 2", class_teacher: null, room: null, mine: false },
  ],
  enrollments: [
    { class_id: "a", student_id: "kofi", enrolled_on: "2025-09-01", ended_on: null },
    // Moved from 2A to 2B on 12 Jan.
    { class_id: "a", student_id: "esi", enrolled_on: "2025-09-01", ended_on: "2026-01-12" },
    { class_id: "b", student_id: "esi", enrolled_on: "2026-01-12", ended_on: null },
    { class_id: "a", student_id: "ama", enrolled_on: "2025-09-01", ended_on: null },
    // Joined 2A on 13 Jan.
    { class_id: "a", student_id: "abena", enrolled_on: "2026-01-13", ended_on: null },
  ],
  students: [
    student("kofi", "Kofi", "Mensah"),
    student("esi", "Esi", "Adjei"),
    student("ama", "Ama", "Owusu"),
    student("abena", "Abena", "Darko"),
  ],
  timetable: [],
};

const SAVED = {
  id: "r1",
  class_id: "a",
  date: "2026-01-14",
  updated_at: "2026-01-14T08:00:00Z",
  notes: "Rainy morning",
  taken_by: "Akua Boateng",
  taken_at: "2026-01-14T08:00:00Z",
  lines: [
    { student_id: "kofi", status: "present" as const, minutes_late: null, reason: null },
    { student_id: "ama", status: "absent" as const, minutes_late: null, reason: "Sick" },
    { student_id: "abena", status: "late" as const, minutes_late: 5, reason: null },
  ],
};

function attendance(overrides: Partial<AttendanceBundle> = {}): AttendanceBundle {
  return {
    generated_at: "2026-01-15T08:00:00Z",
    today: "2026-01-15",
    days_back: 14,
    days_ahead: 14,
    can_create: true,
    can_update: true,
    class_ids: ["a", "b"],
    registers: [SAVED],
    ...overrides,
  };
}

function serve(att: AttendanceBundle = attendance()) {
  mockBundles.school = { data: SCHOOL, loading: false, error: null };
  mockBundles.attendance = { data: att, loading: false, error: null };
}

function queue(state: string, change: Partial<RegisterChange> = {}) {
  mockEntry = {
    loading: false,
    error: null,
    data: {
      summary: {
        id: "register:a:2026-01-14",
        kind: "register",
        state,
        updatedAt: "2026-01-14T09:30:00Z",
        classId: "a",
        className: "Basic 2A",
        date: "2026-01-14",
      },
      change: {
        classId: "a",
        className: "Basic 2A",
        date: "2026-01-14",
        lines: SAVED.lines,
        notes: "Rainy morning",
        baseExists: true,
        baseUpdatedAt: "2026-01-14T08:00:00Z",
        recordedAt: "2026-01-14T09:00:00Z",
        ...change,
      },
    },
  };
}

function open(classId: string, date: string) {
  mockSearchParams.set("class", classId);
  mockSearchParams.set("date", date);
  return render(<OfflineTakeRegisterPage />);
}

const sheetLine = (id: string, name: string, overrides: Partial<SheetLine> = {}): SheetLine => ({
  student_id: id,
  student_number: `STU-${id.toUpperCase()}`,
  full_name: name,
  status: "present",
  minutes_late: null,
  reason: null,
  recorded: true,
  in_class: true,
  ...overrides,
});

function serverSheet(lines: SheetLine[], overrides: Partial<Sheet> = {}): Sheet {
  return {
    id: "r1",
    exists: true,
    class_id: "a",
    class_name: "Basic 2A",
    academic_year: { id: "y", name: "2025/26" },
    date: "2026-01-14",
    weekday: "Wednesday",
    term: { id: "t2", name: "Term 2" },
    can_take: true,
    why_not: null,
    notes: "Rainy morning",
    taken_by: { id: "u2", name: "Yaw Asante" },
    taken_at: "2026-01-14T08:00:00Z",
    updated_at: "2026-01-14T10:00:00Z",
    counts: { present: 0, absent: 0, late: 0, excused: 0, total: 0 },
    lines,
    ...overrides,
  };
}

const names = () =>
  screen.getAllByTestId(/^row-/).map((r) => r.querySelectorAll("td")[1].querySelector("span.font-medium")?.textContent);
const radio = (id: string, label: string) =>
  within(screen.getByTestId(`row-${id}`)).getByRole("radio", { name: label });

beforeEach(() => {
  jest.clearAllMocks();
  mockEntry = { data: null, loading: false, error: null };
  mockEntryIds.length = 0;
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  serve();
});

describe("taking a register on the device", () => {
  it("lists the class on that day: a student who moved or joined is on the right day's register", () => {
    serve(attendance({ registers: [] }));
    const { unmount } = open("a", "2026-01-09");
    expect(names()).toEqual(["Esi Adjei", "Kofi Mensah", "Ama Owusu"]);
    unmount();
    open("a", "2026-01-14");
    expect(names()).toEqual(["Abena Darko", "Kofi Mensah", "Ama Owusu"]);
  });

  it("starts a new register with everyone present, and keeps it untouched: all present is a register too", async () => {
    open("b", "2026-01-14");
    expect(names()).toEqual(["Esi Adjei"]);
    expect(radio("esi", "Present")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("Not taken")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save on this device" }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save).toHaveBeenCalledWith({
      classId: "b",
      className: "Basic 2B",
      date: "2026-01-14",
      lines: [{ student_id: "esi", status: "present", minutes_late: null, reason: null }],
      notes: null,
      baseExists: false,
      baseUpdatedAt: null,
    });
    expect(toast).toHaveBeenCalledWith("Saved on this device");
    // Kept: nothing new to save until something changes again.
    expect(screen.getByRole("button", { name: "Save on this device" })).toBeDisabled();
  });

  it("corrects the downloaded register: marks start from it, and it is the base kept", async () => {
    open("a", "2026-01-14");
    expect(radio("ama", "Absent")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByLabelText("Reason for Ama Owusu")).toHaveValue("Sick");
    expect(screen.getByLabelText("Minutes late for Abena Darko")).toHaveValue(5);
    expect(screen.getByText("Taken by Akua Boateng on 2026-01-14T08:00:00Z")).toBeInTheDocument();

    const button = screen.getByRole("button", { name: "Save on this device" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", "Nothing has changed yet");

    fireEvent.click(radio("ama", "Present"));
    fireEvent.change(screen.getByLabelText("Reason for Ama Owusu"), { target: { value: "  " } });
    fireEvent.change(screen.getByLabelText("Notes"), { target: { value: "  Sunny later  " } });
    expect(button).toBeEnabled();
    fireEvent.click(button);

    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][0]).toEqual({
      classId: "a",
      className: "Basic 2A",
      date: "2026-01-14",
      lines: [
        { student_id: "abena", status: "late", minutes_late: 5, reason: null },
        { student_id: "kofi", status: "present", minutes_late: null, reason: null },
        { student_id: "ama", status: "present", minutes_late: null, reason: null },
      ],
      notes: "Sunny later",
      baseExists: true,
      baseUpdatedAt: "2026-01-14T08:00:00Z",
    });
  });

  it("starts from the marks saved on this device and says they are waiting to be sent", () => {
    queue("pending", {
      lines: [
        { student_id: "kofi", status: "excused", minutes_late: null, reason: "Clinic" },
        { student_id: "ama", status: "present", minutes_late: null, reason: null },
        { student_id: "abena", status: "present", minutes_late: null, reason: null },
      ],
    });
    open("a", "2026-01-14");
    expect(mockEntryIds).toContain("register:a:2026-01-14");
    expect(radio("kofi", "Excused")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByLabelText("Reason for Kofi Mensah")).toHaveValue("Clinic");
    const banner = screen.getByTestId("device-banner");
    expect(banner).toHaveTextContent("sent automatically when you're connected");
    expect(banner).toHaveTextContent("Saved on this device 2026-01-14T09:30:00Z · Waiting to sync");
  });

  it("lists every problem at once, under its student, and keeps nothing", async () => {
    open("a", "2026-01-14");
    fireEvent.click(radio("kofi", "Late"));
    fireEvent.change(screen.getByLabelText("Minutes late for Kofi Mensah"), { target: { value: "700" } });
    fireEvent.change(screen.getByLabelText("Minutes late for Abena Darko"), { target: { value: "-3" } });
    fireEvent.click(screen.getByRole("button", { name: "Save on this device" }));

    expect(
      await within(screen.getByTestId("row-kofi")).findByText("Minutes late must be 600 or fewer."),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId("row-abena")).getByText("Minutes late can't be negative."),
    ).toBeInTheDocument();
    expect(save).not.toHaveBeenCalled();

    // Changing a row clears its message.
    fireEvent.change(screen.getByLabelText("Minutes late for Kofi Mensah"), { target: { value: "10" } });
    expect(within(screen.getByTestId("row-kofi")).queryByText(/600 or fewer/)).not.toBeInTheDocument();
  });

  it("takes minutes late only for Late, and caps text at its column length", () => {
    open("a", "2026-01-14");
    const minutes = screen.getByLabelText("Minutes late for Kofi Mensah");
    expect(minutes).toBeDisabled();
    expect(minutes).toHaveAttribute("max", "600");
    fireEvent.click(radio("kofi", "Late"));
    expect(minutes).toBeEnabled();
    expect(screen.getByLabelText("Reason for Kofi Mensah")).toHaveAttribute("maxLength", "255");
    expect(screen.getByLabelText("Notes")).toHaveAttribute("maxLength", "500");
  });

  it("disables Save with the reason on a day no register can be taken", () => {
    serve(attendance({ registers: [] }));
    open("a", "2026-01-10");
    const button = screen.getByRole("button", { name: "Save on this device" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", "Saturday is not a school day.");
    expect(screen.getByTestId("day-problem")).toHaveTextContent("Saturday is not a school day.");
    expect(radio("kofi", "Absent")).toBeDisabled();
  });

  it("needs create access for a new register and update access to correct one", () => {
    serve(attendance({ can_create: false }));
    const { unmount } = open("b", "2026-01-14");
    let button = screen.getByRole("button", { name: "Save on this device" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", "You can view registers but not take them.");
    unmount();

    serve(attendance({ can_update: false }));
    open("a", "2026-01-14");
    button = screen.getByRole("button", { name: "Save on this device" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("title", "You can view this register but not change it.");
    expect(radio("ama", "Present")).toBeDisabled();
  });

  it("shows a class this device doesn't have as not found", () => {
    open("nope", "2026-01-14");
    expect(document.body).toHaveTextContent(/This class ?doesn.t exist or was deleted\./);
    expect(screen.getByRole("link", { name: "Back to Registers" })).toHaveAttribute("href", "/offline/registers");
  });

  it("discards what is waiting to be sent, after confirming", async () => {
    queue("pending");
    open("a", "2026-01-14");
    fireEvent.click(screen.getByRole("button", { name: "Discard from this device" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("haven't been sent and will be lost");
    expect(discard).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Discard" }));
    await waitFor(() => expect(discard).toHaveBeenCalledWith("register:a:2026-01-14"));
    expect(toast).toHaveBeenCalledWith("Discarded from this device");
  });

  it("shows why a register was refused and lets it be kept again to be sent again", async () => {
    queue("refused", { problem: "Basic 2A has no register on public holidays." });
    open("a", "2026-01-14");
    expect(screen.getByTestId("device-banner")).toHaveTextContent(
      "Not accepted: Basic 2A has no register on public holidays.",
    );
    const button = screen.getByRole("button", { name: "Save on this device" });
    expect(button).toBeEnabled();
    fireEvent.click(button);
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  });
});

describe("a register changed by someone else", () => {
  beforeEach(() => {
    queue("conflict", {
      lines: [
        { student_id: "kofi", status: "present", minutes_late: null, reason: null },
        { student_id: "ama", status: "absent", minutes_late: null, reason: "Sick" },
        { student_id: "abena", status: "excused", minutes_late: null, reason: null },
      ],
      notes: "Mine",
      problem: "Somebody else saved this register first.",
      server: serverSheet(
        [
          sheetLine("abena", "Abena Darko", { status: "late", minutes_late: 5 }),
          sheetLine("kofi", "Kofi Mensah"),
          sheetLine("ama", "Ama Owusu"),
        ],
        { notes: "Theirs" },
      ),
    });
  });

  it("shows yours and theirs student by student, and sends the marks picked", async () => {
    open("a", "2026-01-14");
    expect(screen.getByText(/Yaw Asante saved this register on 2026-01-14T10:00:00Z/)).toBeInTheDocument();
    const kofi = within(screen.getByTestId("conflict-kofi"));
    expect(kofi.getByText("Same")).toBeInTheDocument();
    const ama = within(screen.getByTestId("conflict-ama"));
    expect(ama.getByText("Absent · Sick")).toBeInTheDocument();
    expect(ama.getByText("Present")).toBeInTheDocument();
    // Yours by default.
    expect(ama.getByRole("radio", { name: "Yours for Ama Owusu" })).toBeChecked();

    fireEvent.click(ama.getByRole("radio", { name: "Theirs for Ama Owusu" }));
    fireEvent.click(screen.getByRole("radio", { name: "Theirs for the notes" }));
    fireEvent.click(screen.getByRole("button", { name: "Send with these marks" }));

    await waitFor(() => expect(resolve).toHaveBeenCalledTimes(1));
    expect(resolve).toHaveBeenCalledWith(
      "register:a:2026-01-14",
      [
        { student_id: "abena", status: "excused", minutes_late: null, reason: null },
        { student_id: "kofi", status: "present", minutes_late: null, reason: null },
        { student_id: "ama", status: "present", minutes_late: null, reason: null },
      ],
      "Theirs",
    );
    expect(toast).toHaveBeenCalledWith("Saved on this device");
  });

  it("uses theirs after confirming: drops the device's register and keeps their copy", async () => {
    (readBundle as jest.Mock).mockResolvedValue(attendance());
    open("a", "2026-01-14");
    fireEvent.click(screen.getByRole("button", { name: "Use theirs" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Use theirs" }));
    await waitFor(() => expect(discard).toHaveBeenCalledWith("register:a:2026-01-14"));
    await waitFor(() => expect(saveBundle).toHaveBeenCalledTimes(1));
    const kept = (saveBundle as jest.Mock).mock.calls[0][1] as AttendanceBundle;
    expect(kept.registers).toHaveLength(1);
    expect(kept.registers[0]).toMatchObject({ id: "r1", notes: "Theirs", updated_at: "2026-01-14T10:00:00Z" });
    expect(resolve).not.toHaveBeenCalled();
  });

  it("can only use theirs without update access", () => {
    serve(attendance({ can_update: false }));
    open("a", "2026-01-14");
    const send = screen.getByRole("button", { name: "Send with these marks" });
    expect(send).toBeDisabled();
    expect(send).toHaveAttribute("title", "You can't correct a saved register, so only theirs can be kept.");
    expect(screen.getByRole("button", { name: "Use theirs" })).toBeEnabled();
  });
});

describe("a register sent back because the class changed", () => {
  beforeEach(() => {
    queue("roster_changed", {
      baseExists: false,
      baseUpdatedAt: null,
      lines: [
        { student_id: "kofi", status: "absent", minutes_late: null, reason: null },
        { student_id: "ama", status: "present", minutes_late: null, reason: null },
        { student_id: "abena", status: "present", minutes_late: null, reason: null },
      ],
      notes: null,
      problem: "Basic 2A has students this register doesn't list.",
      missing: [{ student_id: "yaw", full_name: "Yaw Boateng" }],
      dropped: ["Abena Darko"],
      server: serverSheet(
        [
          sheetLine("yaw", "Yaw Boateng", { recorded: false }),
          sheetLine("kofi", "Kofi Mensah", { recorded: false }),
          sheetLine("ama", "Ama Owusu", { recorded: false }),
          sheetLine("abena", "Abena Darko", { in_class: false, recorded: false }),
        ],
        { id: null, exists: false, notes: null, taken_by: null, taken_at: null, updated_at: null },
      ),
    });
  });

  it("shows the server's roster with the device's marks, and who was left out", () => {
    open("a", "2026-01-14");
    expect(names()).toEqual(["Yaw Boateng", "Kofi Mensah", "Ama Owusu"]);
    expect(screen.getByText("Basic 2A has students this register doesn't list.")).toBeInTheDocument();
    expect(screen.getByText(/left out: Abena Darko/)).toBeInTheDocument();
    expect(radio("kofi", "Absent")).toHaveAttribute("aria-checked", "true");
    // The new student starts unmarked.
    for (const label of ["Present", "Absent", "Late", "Excused"]) {
      expect(radio("yaw", label)).toHaveAttribute("aria-checked", "false");
    }
    expect(within(screen.getByTestId("row-yaw")).getByText("New in this class: mark before sending")).toBeInTheDocument();
  });

  it("can't be sent until the new students are marked", async () => {
    open("a", "2026-01-14");
    fireEvent.click(screen.getByRole("button", { name: "Send with these marks" }));
    expect(
      await within(screen.getByTestId("row-yaw")).findByText(
        "Mark Yaw Boateng as present, absent, late or excused.",
      ),
    ).toBeInTheDocument();
    expect(resolve).not.toHaveBeenCalled();

    fireEvent.click(radio("yaw", "Absent"));
    fireEvent.click(screen.getByRole("button", { name: "Send with these marks" }));
    await waitFor(() => expect(resolve).toHaveBeenCalledTimes(1));
    expect(resolve).toHaveBeenCalledWith(
      "register:a:2026-01-14",
      [
        { student_id: "yaw", status: "absent", minutes_late: null, reason: null },
        { student_id: "kofi", status: "absent", minutes_late: null, reason: null },
        { student_id: "ama", status: "present", minutes_late: null, reason: null },
      ],
      null,
    );
  });
});
