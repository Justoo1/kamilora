/**
 * Absence notices on the register: the hint that saving today's register
 * emails the guardians of absent students (only when the email is switched
 * on, only for today), the "Guardian emailed" marker on each line already
 * notified, and the count in the "Saved" toast.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { TakeRegisterContent, savedMessage } from "@/components/attendance/TakeRegisterContent";
import type { Sheet } from "@/lib/attendance";
import { todayIsoInZone } from "@/lib/format";
import { TOAST_EVENT, type ToastDetail } from "@/lib/toast";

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
    formatDateTime: (iso: string) => `at ${iso}`,
  }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "teacher@test.com",
        full_name: "Test Teacher",
        is_admin: false,
        groups: [{ app_name: "attendance", permissions: ["read", "create", "update"] }],
      },
      accessToken: "token",
    },
  }),
}));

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

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const put = apiClient.put as jest.Mock;

const TODAY = todayIsoInZone("UTC");
const EARLIER = "2026-01-14";

const line = (id: string, name: string, overrides: Partial<Sheet["lines"][number]> = {}) => ({
  student_id: id,
  student_number: `STU-${id}`,
  full_name: name,
  status: "present" as const,
  minutes_late: null,
  reason: null,
  recorded: true,
  in_class: true,
  guardian_notified_at: null,
  ...overrides,
});

function sheet(overrides: Partial<Sheet> = {}): Sheet {
  return {
    id: "reg-1",
    exists: true,
    class_id: "class-1",
    class_name: "Primary 3A",
    academic_year: { id: "year-1", name: "2025/26" },
    date: TODAY,
    weekday: "Thursday",
    term: { id: "term-1", name: "Term 2" },
    can_take: true,
    why_not: null,
    notes: null,
    taken_by: { id: "user-1", name: "Test Teacher" },
    taken_at: `${TODAY}T08:05:00Z`,
    updated_at: `${TODAY}T08:05:00Z`,
    counts: { present: 2, absent: 0, late: 0, excused: 0, total: 2 },
    lines: [line("a", "Ama Owusu"), line("c", "Kofi Mensah")],
    absence_notices_enabled: true,
    notices_sent: 0,
    notices_students: 0,
    ...overrides,
  };
}

function serve(s: Sheet) {
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years")) {
      return Promise.resolve([{ id: "year-1", name: "2025/26", is_current: true, terms: [] }]);
    }
    if (path.startsWith("/school/classes/options")) {
      return Promise.resolve([
        { id: "class-1", name: "Primary 3A", academic_year: "2025/26", grade_level: "Primary 3", student_count: 2, capacity: null },
      ]);
    }
    if (path.startsWith("/attendance/sheet")) return Promise.resolve(s);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
}

function open(s: Sheet) {
  mockSearchParams.set("date", s.date);
  serve(s);
  render(<TakeRegisterContent />);
}

const HINT = "Guardians of students marked absent are emailed when you save.";

beforeEach(() => {
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  mockSearchParams.set("class_id", "class-1");
});

it("says guardians are emailed on today's register when the email is on", async () => {
  open(sheet());
  await screen.findByText("Ama Owusu");
  expect(screen.getByText(HINT)).toBeInTheDocument();
});

it("says nothing when the email is off", async () => {
  open(sheet({ absence_notices_enabled: false }));
  await screen.findByText("Ama Owusu");
  expect(screen.queryByText(HINT)).not.toBeInTheDocument();
});

it("says nothing on an earlier day's register", async () => {
  open(sheet({ date: EARLIER }));
  await screen.findByText("Ama Owusu");
  expect(screen.queryByText(HINT)).not.toBeInTheDocument();
});

it("marks each line whose guardians were already emailed", async () => {
  open(
    sheet({
      lines: [
        line("a", "Ama Owusu", { status: "absent", guardian_notified_at: `${TODAY}T08:06:00Z` }),
        line("c", "Kofi Mensah"),
      ],
    }),
  );
  await screen.findByText("Ama Owusu");
  expect(
    within(screen.getByTestId("row-a")).getByText(`Guardian emailed at ${TODAY}T08:06:00Z`),
  ).toBeInTheDocument();
  expect(within(screen.getByTestId("row-c")).queryByText(/Guardian emailed/)).not.toBeInTheDocument();
});

it("says in the toast how many students' guardians were emailed", async () => {
  const toasts: string[] = [];
  const listen = (e: Event) => toasts.push((e as CustomEvent<ToastDetail>).detail.message);
  window.addEventListener(TOAST_EVENT, listen);
  try {
    open(sheet());
    put.mockResolvedValue(
      sheet({
        lines: [
          line("a", "Ama Owusu", { status: "absent", guardian_notified_at: `${TODAY}T09:00:00Z` }),
          line("c", "Kofi Mensah"),
        ],
        notices_sent: 2,
        notices_students: 1,
      }),
    );
    await screen.findByText("Ama Owusu");
    fireEvent.click(within(screen.getByTestId("row-a")).getByRole("radio", { name: "Absent" }));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(toasts).toContain("Saved. Absence notice emailed to the guardians of 1 student."),
    );
  } finally {
    window.removeEventListener(TOAST_EVENT, listen);
  }
});

it("keeps the plain Saved when nobody was emailed", () => {
  expect(savedMessage(sheet())).toBe("Saved");
  expect(savedMessage(sheet({ notices_students: 3 }))).toBe(
    "Saved. Absence notice emailed to the guardians of 3 students.",
  );
});
