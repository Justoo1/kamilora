/**
 * The CRM dashboard (stage R), against a mocked data layer.
 *
 * The cards must show the server's figures for the period, the target card
 * must be absent when no target is set (not a reassuring "0 of 0"), and the
 * Everyone/Mine switch exists only for someone who may see everything.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { DashboardContent } from "@/app/(dashboard)/crm/components/DashboardContent";
import * as crm from "@/lib/crm";
import type { CrmDashboard } from "@/lib/crm";

jest.mock("@/lib/crm", () => ({
  ...jest.requireActual("@/lib/crm"),
  fetchDashboard: jest.fn(),
}));

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn() }),
  usePathname: () => "/crm/dashboard",
  useSearchParams: () => new URLSearchParams(),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ decimalAccuracy: 2, defaultCurrency: "USD" }),
  useOptionalSettings: () => null,
}));

// recharts measures its container; jsdom has no layout, so the charts render
// nothing and the test reads the cards and tables around them.
jest.mock("recharts", () => {
  const Empty = () => null;
  return {
    ResponsiveContainer: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
    BarChart: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
    Bar: Empty,
    XAxis: Empty,
    YAxis: Empty,
    CartesianGrid: Empty,
    Tooltip: Empty,
    Legend: Empty,
  };
});

function board(overrides: Partial<CrmDashboard> = {}): CrmDashboard {
  return {
    date_from: "2026-10-01",
    date_to: "2026-10-13",
    mine: false,
    read_all: false,
    open_count: 7,
    open_expected_revenue: "12000.00",
    open_weighted_revenue: "4100.00",
    unassigned_count: 2,
    won_count: 3,
    won_revenue: "9000.00",
    lost_count: 1,
    lost_revenue: "500.00",
    win_ratio: "75.0",
    avg_days_to_close: "12.5",
    target_amount: null,
    funnel: [{ stage_id: "s1", name: "New", count: 4, expected_revenue: "8000.00" }],
    won_lost_by_month: [],
    lost_by_reason: [{ reason: "Too expensive", count: 1, revenue: "500.00" }],
    top_deals: [
      { id: "o-1", name: "Dog PK crossover", partner_name: "Acme", stage_name: "New", salesperson_name: "Test Sales", expected_revenue: "5000.00", probability: "10" },
    ],
    by_salesperson: [
      { user: { id: "u1", full_name: "Test Sales", email: "sales@test.com" }, open_count: 7, open_expected_revenue: "12000.00", won_count: 3, won_revenue: "9000.00", lost_count: 1 },
    ],
    ...overrides,
  };
}

const fetchDashboard = crm.fetchDashboard as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
});

describe("DashboardContent", () => {
  it("shows the period's figures and no target card when none is set", async () => {
    fetchDashboard.mockResolvedValue(board());
    render(<DashboardContent />);

    expect(await screen.findByText("Dog PK crossover")).toBeInTheDocument();
    expect(screen.getByText("Open opportunities").parentElement?.parentElement).toHaveTextContent("7");
    expect(screen.getByText("Win ratio").parentElement?.parentElement).toHaveTextContent("75%");
    expect(screen.getByText("Avg days to close").parentElement?.parentElement).toHaveTextContent("13");
    expect(screen.getByText("$9,000.00 in the period")).toBeInTheDocument();
    expect(screen.queryByText("Target")).not.toBeInTheDocument();
    // A salesperson gets no scope switch.
    expect(screen.queryByRole("group", { name: "Scope" })).not.toBeInTheDocument();
    expect(fetchDashboard.mock.calls[0][0]).not.toHaveProperty("mine");
  });

  it("shows the target card with attainment once a target exists", async () => {
    fetchDashboard.mockResolvedValue(board({ target_amount: "12000.00", won_revenue: "9000.00" }));
    render(<DashboardContent />);
    await screen.findByText("Dog PK crossover");
    const card = screen.getByText("Target").parentElement?.parentElement;
    expect(card).toHaveTextContent("75%");
    expect(card).toHaveTextContent("$9,000.00 of $12,000.00");
  });

  it("offers Everyone/Mine to a manager and sends `mine` only for Mine", async () => {
    fetchDashboard.mockResolvedValue(board({ read_all: true }));
    render(<DashboardContent />);
    await screen.findByText("Dog PK crossover");
    const group = screen.getByRole("group", { name: "Scope" });
    fireEvent.click(screen.getByRole("button", { name: "Mine" }));
    await waitFor(() => expect(fetchDashboard.mock.calls.at(-1)[0]).toMatchObject({ mine: true }));
    expect(group).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Everyone" }));
    await waitFor(() => expect(fetchDashboard.mock.calls.at(-1)[0]).not.toHaveProperty("mine"));
  });

  it("changing the period sends new dates", async () => {
    fetchDashboard.mockResolvedValue(board());
    render(<DashboardContent />);
    await screen.findByText("Dog PK crossover");
    const first = fetchDashboard.mock.calls[0][0];
    expect(first.date_from).toMatch(/^\d{4}-\d{2}-01$/);
    fireEvent.change(screen.getByLabelText("Period"), { target: { value: "year" } });
    await waitFor(() => expect(fetchDashboard.mock.calls.at(-1)[0].date_from).toMatch(/^\d{4}-01-01$/));
  });
});
