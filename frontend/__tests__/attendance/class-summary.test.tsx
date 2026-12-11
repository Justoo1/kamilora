/**
 * The class summary's class picker lists the current year's classes, or
 * every year's when "All years" is in the URL.
 */

import { render, screen, waitFor } from "@/test-utils";
import { ClassSummaryContent } from "@/components/attendance/ClassSummaryContent";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/attendance/reports/class"),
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

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;

const years = [
  { id: "y-old", name: "2024/25", is_current: false, terms: [] },
  { id: "y-now", name: "2025/26", is_current: true, terms: [] },
];

const classCalls = () =>
  get.mock.calls
    .map(([path]) => path as string)
    .filter((p) => p.startsWith("/school/classes/options"));

beforeEach(() => {
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  get.mockImplementation((path: string) => {
    if (path.startsWith("/school/academic-years")) return Promise.resolve(years);
    if (path.startsWith("/school/classes/options"))
      return Promise.resolve([
        { id: "c1", name: "Primary 3A", academic_year: "2025/26", grade_level: "P3", student_count: 20, capacity: null },
      ]);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

it("offers the current year's classes first", async () => {
  render(<ClassSummaryContent />);
  await waitFor(() => expect(classCalls().length).toBeGreaterThan(0));
  expect(classCalls().every((p) => p.includes("academic_year_id=y-now"))).toBe(true);
  expect(screen.getByText("Pick a class to see its attendance for a term.")).toBeInTheDocument();
});

it("offers every year's classes when All years is chosen", async () => {
  mockSearchParams.set("year", "all");
  render(<ClassSummaryContent />);
  await waitFor(() => expect(classCalls().length).toBeGreaterThan(0));
  expect(classCalls().some((p) => p.includes("academic_year_id"))).toBe(false);
});
