/**
 * The chemical register's "Sort by" control: picking a field sends it to
 * the backend's `sort` param, and the direction toggle flips the `-` prefix.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import ChemicalRegisterPage from "@/app/(dashboard)/chem-inventory/chemicals/page";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/chem-inventory/chemicals"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

// useUrlFilters writes filters to the URL with history.replaceState — no
// navigation — so that is where a filter change shows up.
const replaceState = jest.spyOn(window.history, "replaceState");

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "tech@test.com",
        full_name: "Test Technician",
        is_admin: false,
        active: true,
        email_verified: true,
        is_locked: false,
        last_login: null,
        profile: null,
        groups: [{ app_name: "chem_inventory", permissions: ["read", "create", "update", "delete"] }],
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
    getBlob: jest.fn(),
  },
  ApiError: class ApiError extends Error {},
}));

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;

function chemical(overrides: Record<string, unknown> = {}) {
  return {
    id: `chem-${Math.random()}`,
    chemical_number: "C000001 - 01",
    name: "Acetone",
    barcode: "CHEM-0001",
    date_open_start: null,
    date_received: "2026-01-01",
    department: "Analytical",
    active: true,
    version: 1,
    created_at: "2026-01-01T00:00:00Z",
    entered_date: "01-Jan-26",
    ...overrides,
  };
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  get.mockResolvedValue({
    items: [chemical()],
    total: 1,
    page: 1,
    size: 25,
    pages: 1,
  });
});

describe("Chemical register — sort by field", () => {
  it("defaults to no explicit sort (the backend's own newest-received order)", async () => {
    render(<ChemicalRegisterPage />);
    await screen.findByText("Acetone");

    const url = get.mock.calls[0][0] as string;
    expect(url).not.toContain("sort=");
  });

  it("the direction toggle is hidden until a field is chosen", async () => {
    render(<ChemicalRegisterPage />);
    await screen.findByText("Acetone");
    expect(screen.queryByRole("button", { name: /ascending|descending/i })).not.toBeInTheDocument();
  });

  it("picking a field writes it to the URL, descending by default", async () => {
    render(<ChemicalRegisterPage />);
    await screen.findByText("Acetone");

    fireEvent.change(screen.getByLabelText(/sort by/i), {
      target: { value: "name" },
    });

    await waitFor(() =>
      expect(replaceState).toHaveBeenCalledWith(null, "", expect.stringContaining("sort=name")),
    );
  });

  it("once a field is in the URL, fetches with the '-' prefix for descending", async () => {
    mockSearchParams.set("sort", "department");
    render(<ChemicalRegisterPage />);

    await waitFor(() =>
      expect(get).toHaveBeenCalledWith(expect.stringContaining("sort=-department")),
    );
  });

  it("the direction toggle flips an already-chosen field to ascending", async () => {
    mockSearchParams.set("sort", "department");
    render(<ChemicalRegisterPage />);
    await screen.findByText("Acetone");

    fireEvent.click(screen.getByRole("button", { name: /descending/i }));

    await waitFor(() =>
      expect(replaceState).toHaveBeenCalledWith(null, "", expect.stringContaining("dir=asc")),
    );
  });
});
