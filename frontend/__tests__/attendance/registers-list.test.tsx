/**
 * The register list (`/attendance/registers`): filters in the URL go into the
 * request, and clicking a heading sorts on the server (`sort=date`, then
 * `sort=-date`).
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { RegisterListContent } from "@/components/attendance/RegisterListContent";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/attendance/registers"),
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

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "head@test.com",
        full_name: "Head Teacher",
        is_admin: false,
        groups: [{ app_name: "attendance", permissions: ["read", "create", "update", "delete"] }],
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

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const post = apiClient.post as jest.Mock;

const register = {
  id: "reg-1",
  class_id: "class-1",
  class_name: "Primary 3A",
  academic_year: "2025/26",
  date: "2026-01-14",
  term_id: "term-1",
  term_name: "Term 2",
  present: 20,
  absent: 2,
  late: 1,
  excused: 0,
  total: 23,
  taken_by: { id: "user-1", name: "Test Teacher" },
  taken_at: "2026-01-14T08:05:00Z",
};

const registerCalls = () =>
  get.mock.calls.map(([path]) => path as string).filter((p) => p.startsWith("/attendance/registers"));

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years")) return Promise.resolve([]);
    if (path.startsWith("/school/classes/options")) return Promise.resolve([]);
    if (path.startsWith("/attendance/registers")) {
      return Promise.resolve({ items: [register], total: 1, page: 1, size: 25, pages: 1 });
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

it("sends the filters from the URL with the request", async () => {
  mockSearchParams.set("class_id", "class-1");
  mockSearchParams.set("term_id", "term-1");
  mockSearchParams.set("date_from", "2026-01-01");
  mockSearchParams.set("date_to", "2026-01-31");
  mockSearchParams.set("q", "3A");
  render(<RegisterListContent />);
  await screen.findByText("Primary 3A");

  const url = new URL(registerCalls()[0], "http://x");
  expect(url.pathname).toBe("/attendance/registers");
  expect(Object.fromEntries(url.searchParams)).toEqual({
    q: "3A",
    class_id: "class-1",
    term_id: "term-1",
    date_from: "2026-01-01",
    date_to: "2026-01-31",
    page: "1",
    size: "25",
  });
});

it("doesn't ask for a date range that ends before it starts", async () => {
  mockSearchParams.set("date_from", "2026-02-01");
  mockSearchParams.set("date_to", "2026-01-01");
  render(<RegisterListContent />);
  expect(
    (await screen.findAllByText("Date to must be on or after Date from.")).length,
  ).toBeGreaterThan(0);
  expect(registerCalls()).toHaveLength(0);
});

it("sorts by a heading on the server: ascending, then descending", async () => {
  render(<RegisterListContent />);
  await screen.findByText("Primary 3A");
  expect(registerCalls()[0]).not.toContain("sort=");

  fireEvent.click(screen.getByRole("button", { name: /^Date/ }));
  await waitFor(() => expect(registerCalls().at(-1)).toContain("sort=date"));
  expect(window.location.search).toContain("sort=date");

  fireEvent.click(screen.getByRole("button", { name: /^Date/ }));
  await waitFor(() => expect(registerCalls().at(-1)).toContain("sort=-date"));

  fireEvent.click(screen.getByRole("button", { name: /^Taken by/ }));
  await waitFor(() => expect(registerCalls().at(-1)).toContain("sort=taken_by"));
});

it("puts the search into the request and the URL", async () => {
  render(<RegisterListContent />);
  await screen.findByText("Primary 3A");
  fireEvent.change(screen.getByLabelText("Search registers by class"), { target: { value: "Primary" } });
  await waitFor(() => expect(registerCalls().at(-1)).toContain("q=Primary"));
  expect(window.location.search).toContain("q=Primary");
});

it("lists the registers a bulk delete refused, with the reason", async () => {
  post.mockResolvedValue({
    deleted: 0,
    failed: [{ id: "reg-1", label: "Primary 3A, 14 Jan 2026", reason: "Not allowed." }],
  });
  render(<RegisterListContent />);
  await screen.findByText("Primary 3A");
  fireEvent.click(screen.getByLabelText(/Select the register of Primary 3A/));
  fireEvent.click(screen.getByRole("button", { name: "Delete (1)" }));
  fireEvent.click(screen.getByRole("button", { name: "Delete permanently" }));

  await waitFor(() =>
    expect(post).toHaveBeenCalledWith("/attendance/registers/bulk-delete", { ids: ["reg-1"] }),
  );
  expect(await screen.findByText(/1 could not be deleted/)).toBeInTheDocument();
  expect(screen.getByText("Primary 3A, 14 Jan 2026")).toBeInTheDocument();
});

describe("the year", () => {
  const years = [
    { id: "y-old", name: "2024/25", is_current: false, terms: [] },
    { id: "y-now", name: "2025/26", is_current: true, terms: [] },
  ];

  beforeEach(() => {
    const base = get.getMockImplementation()!;
    get.mockImplementation((path: string) =>
      path.startsWith("/school/academic-years") ? Promise.resolve(years) : base(path),
    );
  });

  it("opens on the current year: its registers and its classes", async () => {
    render(<RegisterListContent />);
    await screen.findByText("Primary 3A");
    const url = new URL(registerCalls()[0], "http://x");
    expect(url.searchParams.get("academic_year_id")).toBe("y-now");
    const classCalls = get.mock.calls
      .map(([path]) => path as string)
      .filter((p) => p.startsWith("/school/classes/options"));
    expect(classCalls.length).toBeGreaterThan(0);
    expect(classCalls.every((p) => p.includes("academic_year_id=y-now"))).toBe(true);
  });

  it("asks for every year's registers when All years is chosen", async () => {
    mockSearchParams.set("year", "all");
    render(<RegisterListContent />);
    await screen.findByText("Primary 3A");
    expect(registerCalls()[0]).not.toContain("academic_year_id");
  });

  it("sorts by the total on the server", async () => {
    render(<RegisterListContent />);
    await screen.findByText("Primary 3A");
    fireEvent.click(screen.getByRole("button", { name: /^Total/ }));
    await waitFor(() => expect(registerCalls().at(-1)).toContain("sort=total"));
  });
});
