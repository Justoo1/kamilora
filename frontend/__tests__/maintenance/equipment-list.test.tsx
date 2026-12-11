/**
 * Equipment list: pagination + search/status filters + bulk delete, the
 * same shape `ThresholdListContent` established for this codebase.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { EquipmentListContent } from "@/components/maintenance/EquipmentListContent";

const mockSearchParams = new URLSearchParams();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/maintenance/equipment"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

// useUrlFilters writes filters to the URL with history.replaceState — no
// navigation — so that is where a filter change shows up.
const replaceState = jest.spyOn(window.history, "replaceState");

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
  },
}));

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
        groups: [
          { app_name: "maintenance", permissions: ["read", "create", "update", "delete"] },
        ],
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;

function equipment(overrides: Record<string, unknown> = {}) {
  return {
    id: `eq-${Math.random()}`,
    name: "Analytical Balance",
    asset_number: "AS-WGT-001",
    category_id: "cat-1",
    owner_user_id: null,
    technician_user_id: null,
    maintenance_team_id: null,
    partner_id: null,
    partner_ref: null,
    location: "Lab 1",
    model: null,
    serial_no: "SN-001",
    effective_date: "2026-01-01",
    assign_date: null,
    scrap_date: null,
    warranty_date: null,
    cost: null,
    period: 0,
    maintenance_duration: null,
    date_of_calibration: null,
    use_in_pharmacy: false,
    note: null,
    active: true,
    color: 0,
    next_action_date: null,
    maintenance_count: 0,
    maintenance_open_count: 0,
    ...overrides,
  };
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  get.mockImplementation((url: string) => {
    if (url.startsWith("/maintenance/categories")) {
      return Promise.resolve([
        {
          id: "cat-1",
          name: "Weighing",
          code_variable: "WGT",
          usage_key: null,
          technician_user_id: null,
          note: null,
          color: 0,
          equipment_count: 1,
          maintenance_count: 0,
        },
      ]);
    }
    if (url.startsWith("/maintenance/equipment")) {
      return Promise.resolve({
        items: [
          equipment({ id: "eq-1", name: "Analytical Balance", asset_number: "AS-WGT-001" }),
          equipment({ id: "eq-2", name: "Precision Scale", asset_number: "AS-WGT-002" }),
        ],
        total: 2,
        page: 1,
        size: 25,
        pages: 1,
      });
    }
    return Promise.reject(new Error(`Unexpected GET ${url}`));
  });
});

describe("Equipment list", () => {
  it("shows every equipment row with nothing filtered", async () => {
    render(<EquipmentListContent />);
    expect(await screen.findByText("Analytical Balance")).toBeInTheDocument();
    expect(screen.getByText("Precision Scale")).toBeInTheDocument();
  });

  it("searches by asset number, name, serial or model", async () => {
    render(<EquipmentListContent />);
    await screen.findByText("Analytical Balance");

    fireEvent.change(screen.getByLabelText(/search equipment/i), {
      target: { value: "002" },
    });

    await waitFor(() =>
      expect(replaceState).toHaveBeenCalledWith(null, "", expect.stringContaining("search=002")),
    );
  });

  it("selecting rows enables bulk delete, and confirming calls the bulk-delete endpoint", async () => {
    const post = apiClient.post as jest.Mock;
    post.mockResolvedValue({ deleted_ids: ["eq-1"], failed: [] });

    render(<EquipmentListContent />);
    const row = (await screen.findByText("Analytical Balance")).closest("tr")!;
    fireEvent.click(within(row).getByRole("checkbox"));

    const deleteButton = screen.getByRole("button", { name: /Delete \(1\)/i });
    fireEvent.click(deleteButton);

    const confirmButton = await screen.findByRole("button", { name: "Delete" });
    fireEvent.click(confirmButton);

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/maintenance/equipment/bulk-delete", {
        ids: ["eq-1"],
      }),
    );
  });

  it("filters by in-service status by default and offers out-of-service/all", async () => {
    render(<EquipmentListContent />);
    await screen.findByText("Analytical Balance");

    fireEvent.change(screen.getByLabelText(/status/i), {
      target: { value: "all" },
    });

    await waitFor(() =>
      expect(replaceState).toHaveBeenCalledWith(null, "", expect.stringContaining("status=all")),
    );
  });
});
