/**
 * Taking a register (`/attendance/take?class_id=&date=`).
 *
 * What a teacher relies on: a row error from the server lands under the
 * student it is about (the server indexes the lines it was sent, which skip
 * the greyed students who left the class); those greyed lines are never
 * sent; and on a day no register can be taken, Save is disabled and says why.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { TakeRegisterContent } from "@/components/attendance/TakeRegisterContent";
import type { Sheet } from "@/lib/attendance";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/attendance/take"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
  useParams: jest.fn(() => ({})),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
  }),
}));

let mockPermissions = ["read", "create", "update"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "teacher@test.com",
        full_name: "Test Teacher",
        is_admin: false,
        groups: [{ app_name: "attendance", permissions: mockPermissions }],
      },
      accessToken: "token",
    },
  }),
}));

// Registers kept on this device (taken offline) and not sent yet.
let mockOutbox: { id: string; state: string }[] = [];
jest.mock("@/lib/offline/use-offline", () => ({
  useOfflineState: () => ({ ready: true, outbox: mockOutbox, waiting: 0, attention: 0 }),
}));

// The audit trail has its own tests; here it only needs to stay quiet.
jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => null }));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    put: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
    getBlob: jest.fn(),
  },
}));

import { ApiError, apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const put = apiClient.put as jest.Mock;

const line = (id: string, name: string, overrides: Partial<Sheet["lines"][number]> = {}) => ({
  student_id: id,
  student_number: `STU-${id}`,
  full_name: name,
  status: "present" as const,
  minutes_late: null,
  reason: null,
  recorded: true,
  in_class: true,
  ...overrides,
});

function sheet(overrides: Partial<Sheet> = {}): Sheet {
  return {
    id: "reg-1",
    exists: true,
    class_id: "class-1",
    class_name: "Primary 3A",
    academic_year: { id: "year-1", name: "2025/26" },
    date: "2026-01-14",
    weekday: "Wednesday",
    term: { id: "term-1", name: "Term 2" },
    can_take: true,
    why_not: null,
    notes: null,
    taken_by: { id: "user-1", name: "Test Teacher" },
    taken_at: "2026-01-14T08:05:00Z",
    updated_at: "2026-01-14T08:05:00Z",
    counts: { present: 3, absent: 0, late: 0, excused: 0, total: 3 },
    lines: [
      line("a", "Ama Owusu"),
      // Left the class after the register was taken: shown, never sent.
      line("b", "Efua Asare", { in_class: false }),
      line("c", "Kofi Mensah"),
    ],
    ...overrides,
  };
}

function serve(s: Sheet) {
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years")) {
      return Promise.resolve([
        { id: "year-1", name: "2025/26", is_current: true, terms: [] },
      ]);
    }
    if (path.startsWith("/school/classes/options")) {
      return Promise.resolve([
        { id: "class-1", name: "Primary 3A", academic_year: "2025/26", grade_level: "Primary 3", student_count: 3, capacity: null },
      ]);
    }
    if (path.startsWith("/attendance/sheet")) return Promise.resolve(s);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read", "create", "update"];
  mockOutbox = [];
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  mockSearchParams.set("class_id", "class-1");
  mockSearchParams.set("date", "2026-01-14");
});

it("loads the sheet for the class and date in the URL", async () => {
  serve(sheet());
  render(<TakeRegisterContent />);
  await screen.findByText("Ama Owusu");
  expect(get).toHaveBeenCalledWith("/attendance/sheet?class_id=class-1&date=2026-01-14");
});

it("never sends a line for a student who is no longer in the class", async () => {
  serve(sheet());
  put.mockResolvedValue(sheet({ lines: [line("a", "Ama Owusu", { status: "absent" }), line("c", "Kofi Mensah")] }));
  render(<TakeRegisterContent />);
  await screen.findByText("Ama Owusu");

  // The greyed line is shown, with why.
  expect(within(screen.getByTestId("row-b")).getByText(/No longer in this class/)).toBeInTheDocument();

  const ama = within(screen.getByTestId("row-a"));
  fireEvent.click(ama.getByRole("radio", { name: "Absent" }));
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  const [path, body] = put.mock.calls[0];
  expect(path).toBe("/attendance/sheet?class_id=class-1&date=2026-01-14");
  expect(body.lines.map((l: { student_id: string }) => l.student_id)).toEqual(["a", "c"]);
  expect(body.lines[0]).toMatchObject({ student_id: "a", status: "absent", minutes_late: null });
});

it("puts a row error under the student it is about, not the line number", async () => {
  serve(sheet());
  // Index 1 of what was sent is Kofi (Efua, greyed, was skipped). A naive
  // mapping to the sheet's own lines would blame Efua.
  put.mockRejectedValue(
    new ApiError("Not saved", 422, null, {
      fields: {
        "lines.1.student_id": "Kofi Mensah is not in Primary 3A on 14 Jan 2026.",
        lines: "Yaw Boateng is missing from the register.",
      },
    }),
  );
  render(<TakeRegisterContent />);
  await screen.findByText("Ama Owusu");

  fireEvent.click(within(screen.getByTestId("row-a")).getByRole("radio", { name: "Late" }));
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  const message = await screen.findByText("Kofi Mensah is not in Primary 3A on 14 Jan 2026.");
  expect(screen.getByTestId("row-c")).toContainElement(message);
  expect(screen.getByTestId("row-a")).not.toContainElement(message);
  expect(screen.getByTestId("row-b")).not.toContainElement(message);
  // What no row owns goes in the banner.
  expect(screen.getByRole("alert")).toHaveTextContent("Yaw Boateng is missing from the register.");
});

it("keeps the live counts in step with the marks", async () => {
  serve(sheet());
  render(<TakeRegisterContent />);
  await screen.findByText("Ama Owusu");
  expect(screen.getByTestId("count-present")).toHaveTextContent("2");

  fireEvent.click(within(screen.getByTestId("row-c")).getByRole("radio", { name: "Late" }));
  expect(screen.getByTestId("count-present")).toHaveTextContent("1");
  expect(screen.getByTestId("count-late")).toHaveTextContent("1");

  fireEvent.click(screen.getByRole("button", { name: "Mark all present" }));
  expect(screen.getByTestId("count-present")).toHaveTextContent("2");
  expect(screen.getByTestId("count-late")).toHaveTextContent("0");
});

it("disables Save with the server's reason when no register can be taken", async () => {
  serve(
    sheet({
      id: null,
      exists: false,
      can_take: false,
      why_not: "Saturday is not a school day.",
      taken_by: null,
      taken_at: null,
      lines: [line("a", "Ama Owusu", { recorded: false })],
    }),
  );
  render(<TakeRegisterContent />);
  await screen.findByText("Ama Owusu");

  const save = screen.getByRole("button", { name: "Save register" });
  expect(save).toBeDisabled();
  expect(save).toHaveAttribute("title", "Saturday is not a school day.");
  expect(screen.getByRole("status")).toHaveTextContent("Saturday is not a school day.");
  // Nothing on the sheet can be changed either.
  expect(screen.getByRole("radio", { name: "Absent" })).toBeDisabled();
});

it("enables Save on a new register without any change: all present is a register too", async () => {
  serve(
    sheet({
      id: null,
      exists: false,
      taken_by: null,
      taken_at: null,
      lines: [line("a", "Ama Owusu", { recorded: false }), line("c", "Kofi Mensah", { recorded: false })],
    }),
  );
  render(<TakeRegisterContent />);
  await screen.findByText("Ama Owusu");
  expect(screen.getByRole("button", { name: "Save register" })).toBeEnabled();
});

it("keeps Save disabled on a saved register until something changes", async () => {
  serve(sheet({ lines: [line("a", "Ama Owusu"), line("c", "Kofi Mensah")] }));
  render(<TakeRegisterContent />);
  await screen.findByText("Ama Owusu");
  const save = screen.getByRole("button", { name: "Save changes" });
  expect(save).toBeDisabled();
  expect(save).toHaveAttribute("title", "Nothing has changed yet");

  fireEvent.click(within(screen.getByTestId("row-a")).getByRole("radio", { name: "Excused" }));
  expect(save).toBeEnabled();
});

it("shows a viewer the register read-only", async () => {
  mockPermissions = ["read"];
  serve(sheet({ lines: [line("a", "Ama Owusu")] }));
  render(<TakeRegisterContent />);
  await screen.findByText("Ama Owusu");
  const save = screen.getByRole("button", { name: "Save changes" });
  expect(save).toBeDisabled();
  expect(save).toHaveAttribute("title", "You can view this register but not change it.");
  expect(screen.getByRole("radio", { name: "Absent" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Mark all present" })).not.toBeInTheDocument();
});

it("only takes minutes late for a student marked Late", async () => {
  serve(sheet({ lines: [line("a", "Ama Owusu")] }));
  render(<TakeRegisterContent />);
  await screen.findByText("Ama Owusu");
  const minutes = screen.getByLabelText("Minutes late for Ama Owusu");
  expect(minutes).toBeDisabled();
  fireEvent.click(screen.getByRole("radio", { name: "Late" }));
  expect(minutes).toBeEnabled();
  expect(minutes).toHaveAttribute("max", "600");
});

describe("a register saved on this device and not sent", () => {
  it("says so and links to it on the offline register page", async () => {
    mockOutbox = [{ id: "register:class-1:2026-01-14", state: "pending" }];
    serve(sheet());
    render(<TakeRegisterContent />);
    await screen.findByText("Ama Owusu");
    const note = screen.getByTestId("offline-queued");
    expect(note).toHaveTextContent(
      "Changes to this register are saved on this device and not sent yet (Waiting to sync).",
    );
    expect(within(note).getByRole("link", { name: "Open them on this device" })).toHaveAttribute(
      "href",
      "/offline/registers/take?class=class-1&date=2026-01-14",
    );
  });

  it("says nothing for another day's or another class's register", async () => {
    mockOutbox = [
      { id: "register:class-1:2026-01-13", state: "pending" },
      { id: "register:class-2:2026-01-14", state: "conflict" },
    ];
    serve(sheet());
    render(<TakeRegisterContent />);
    await screen.findByText("Ama Owusu");
    expect(screen.queryByTestId("offline-queued")).not.toBeInTheDocument();
  });
});
