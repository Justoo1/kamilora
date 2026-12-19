/**
 * Unmarked lessons: the summary line, each row opening its lesson's register,
 * the span refused under "To" (backwards or longer than the API takes) both
 * before asking and when the server says so, filters and sort in the request.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import {
  UnmarkedLessonsContent,
  mondayOf,
  spanDays,
  spanProblem,
} from "@/components/attendance/UnmarkedLessonsContent";

const mockSearchParams = new URLSearchParams();
const push = jest.fn();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/attendance/reports/unmarked"),
  useRouter: jest.fn(() => ({ push, replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => `d:${iso}`,
    formatDateTime: (iso: string) => iso,
  }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "head@test.com",
        full_name: "Head Teacher",
        is_admin: false,
        groups: [{ app_name: "attendance", permissions: ["read"] }],
      },
      accessToken: "token",
    },
  }),
}));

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

const period = { id: "p1", name: "Period 1", sequence: 1, start_time: "08:00:00", end_time: "08:40:00" };
const page = {
  date_from: "2026-12-14",
  date_to: "2026-12-18",
  expected: 40,
  unmarked_total: 3,
  items: [
    {
      date: "2026-12-14",
      weekday: "Monday",
      class_id: "c1",
      class_name: "Basic 3A",
      period,
      subject: "Mathematics",
      teacher: { id: "t1", name: "Kwame Asante" },
    },
    {
      date: "2026-12-15",
      weekday: "Tuesday",
      class_id: "c2",
      class_name: "Basic 4B",
      period,
      subject: "Science",
      teacher: null,
    },
  ],
  total: 3,
  page: 1,
  size: 50,
  pages: 1,
};

const unmarkedCalls = () =>
  get.mock.calls.map(([p]) => p as string).filter((p) => p.startsWith("/attendance/reports/unmarked-lessons"));

beforeEach(() => {
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years"))
      return Promise.resolve([{ id: "y1", name: "2026/27", is_current: true, terms: [] }]);
    if (path.startsWith("/school/classes/options"))
      return Promise.resolve([
        { id: "c1", name: "Basic 3A", academic_year: "2026/27", grade_level: "B3", student_count: 20, capacity: null },
      ]);
    if (path.startsWith("/school/teachers/options")) return Promise.resolve([{ id: "t1", name: "Kwame Asante" }]);
    if (path.startsWith("/attendance/reports/unmarked-lessons")) return Promise.resolve(page);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

describe("the span helpers", () => {
  it("count both ends and find the week's Monday", () => {
    expect(spanDays("2026-12-14", "2026-12-14")).toBe(1);
    expect(spanDays("2026-12-01", "2026-12-31")).toBe(31);
    expect(mondayOf("2026-12-19")).toBe("2026-12-14"); // a Saturday
    expect(mondayOf("2026-12-14")).toBe("2026-12-14");
    expect(mondayOf("2026-12-20")).toBe("2026-12-14"); // a Sunday
  });

  it("refuse a backwards span or one over the limit", () => {
    expect(spanProblem("2026-12-10", "2026-12-01")).toBe("Date to must be on or after Date from.");
    expect(spanProblem("2026-01-01", "2026-12-01")).toBe("Choose at most 120 days at a time.");
    expect(spanProblem("2026-09-01", "2026-12-01")).toBeNull();
  });
});

it("asks for the API's default span and says how many lessons have no register", async () => {
  render(<UnmarkedLessonsContent />);
  expect(await screen.findByText("Mathematics")).toBeInTheDocument();
  expect(unmarkedCalls()[0]).toBe("/attendance/reports/unmarked-lessons?page=1&size=50");
  const summary = screen.getByText("3 of 40").closest("p")!;
  expect(summary).toHaveTextContent("3 of 40 lessons have no register, d:2026-12-14 – d:2026-12-18.");
  expect(screen.getByText("No teacher")).toBeInTheDocument();
  expect(screen.getAllByText("08:00–08:40")).toHaveLength(2);
});

it("opens the lesson's register from a row", async () => {
  render(<UnmarkedLessonsContent />);
  const link = await screen.findByRole("link", { name: /Take the register of Basic 3A, Mathematics/ });
  expect(link).toHaveAttribute(
    "href",
    "/attendance/lessons/take?class_id=c1&period_id=p1&date=2026-12-14",
  );
  fireEvent.click(screen.getByText("Science"));
  expect(push).toHaveBeenCalledWith("/attendance/lessons/take?class_id=c2&period_id=p1&date=2026-12-15");
});

it("refuses a span over the limit under the To field without asking", async () => {
  mockSearchParams.set("date_from", "2026-01-01");
  mockSearchParams.set("date_to", "2026-12-18");
  render(<UnmarkedLessonsContent />);
  const message = await screen.findAllByText("Choose at most 120 days at a time.");
  expect(message.length).toBeGreaterThan(0);
  expect(screen.getByLabelText("Date to")).toHaveAttribute("aria-describedby", "unmarked-to-error");
  expect(unmarkedCalls()).toHaveLength(0);
});

it("refuses a span ending before it starts", async () => {
  mockSearchParams.set("date_from", "2026-12-10");
  mockSearchParams.set("date_to", "2026-12-01");
  render(<UnmarkedLessonsContent />);
  expect((await screen.findAllByText("Date to must be on or after Date from.")).length).toBeGreaterThan(0);
  expect(unmarkedCalls()).toHaveLength(0);
});

it("shows the server's refusal under the To field", async () => {
  get.mockImplementation((path: string) => {
    if (path.startsWith("/attendance/reports/unmarked-lessons"))
      return Promise.reject(
        new ApiError("Date to Choose at most 120 days at a time.", 422, "validation_error", {
          fields: { date_to: "Choose at most 120 days at a time." },
        }),
      );
    return Promise.resolve([]);
  });
  render(<UnmarkedLessonsContent />);
  await waitFor(() => expect(screen.getByLabelText("Date to")).toHaveAttribute("aria-invalid", "true"));
  expect(screen.getAllByText("Choose at most 120 days at a time.").length).toBeGreaterThan(0);
});

it("sends filters, search and sort from the URL", async () => {
  mockSearchParams.set("teacher_id", "t1");
  mockSearchParams.set("class_id", "c1");
  mockSearchParams.set("q", "math");
  mockSearchParams.set("sort", "teacher");
  mockSearchParams.set("dir", "desc");
  mockSearchParams.set("page", "2");
  render(<UnmarkedLessonsContent />);
  await screen.findByText("Mathematics");
  expect(unmarkedCalls()[0]).toBe(
    "/attendance/reports/unmarked-lessons?q=math&teacher_id=t1&class_id=c1&sort=-teacher&page=2&size=50",
  );
  expect(screen.getByText(/3 match these filters\./)).toBeInTheDocument();
});

it("sorts by a heading, starting at page 1", async () => {
  render(<UnmarkedLessonsContent />);
  await screen.findByText("Mathematics");
  fireEvent.click(screen.getByRole("button", { name: /Subject/ }));
  await waitFor(() =>
    expect(unmarkedCalls()).toContain("/attendance/reports/unmarked-lessons?sort=subject&page=1&size=50"),
  );
});

it("says every lesson has a register when none is missing", async () => {
  get.mockImplementation((path: string) => {
    if (path.startsWith("/attendance/reports/unmarked-lessons"))
      return Promise.resolve({ ...page, unmarked_total: 0, items: [], total: 0, pages: 0 });
    return Promise.resolve([]);
  });
  render(<UnmarkedLessonsContent />);
  expect(
    await screen.findByText("Every lesson has a register, d:2026-12-14 – d:2026-12-18."),
  ).toBeInTheDocument();
  expect(screen.getByText("0 of 40")).toBeInTheDocument();
});
