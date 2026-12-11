/**
 * The CRM report screen (stage R): the filters it sends, the rows it shows,
 * and the files it fetches — the Test Management screen with CRM's filters.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ReportView } from "@/app/(dashboard)/crm/components/ReportView";
import { ReportsIndex } from "@/app/(dashboard)/crm/components/ReportsIndex";
import * as crm from "@/lib/crm";
import * as directory from "@/lib/user-directory";
import { apiClient } from "@/lib/api-client";
import type { CrmReportData, CrmReportInfo } from "@/lib/crm";

jest.mock("@/lib/crm", () => ({
  ...jest.requireActual("@/lib/crm"),
  getCrmReports: jest.fn(),
  getCrmReport: jest.fn(),
  fetchTeams: jest.fn(),
}));

jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: jest.fn(),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: { getBlob: jest.fn() },
}));

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn() }),
  usePathname: () => "/crm/reports",
  useSearchParams: () => new URLSearchParams(),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ decimalAccuracy: 2, defaultCurrency: "USD" }),
  useOptionalSettings: () => null,
}));

const REPORTS: CrmReportInfo[] = [
  { key: "pipeline-by-stage", title: "Pipeline by Stage", description: "What is open now.", filters: { dates: false, salesperson: true, team: true }, section: "pipeline", allowed: true },
  { key: "lost-reasons", title: "Lost Reasons", description: "Why deals were lost.", filters: { dates: true, salesperson: true, team: true }, section: "outcomes", allowed: true },
];

const DATA: CrmReportData = {
  key: "lost-reasons",
  title: "Lost Reasons",
  row_count: 2,
  sheets: [
    {
      name: "By reason",
      headers: ["Reason", "Lost", "Expected revenue lost", "Share %"],
      preamble: ["Salesperson: all", "Dates: 2026-07-15 to 2026-10-13"],
      rows: [
        ["Too expensive", 2, 1500, 66.7],
        ["All reasons", 3, 2100, 100],
      ],
    },
    {
      name: "Lost opportunities",
      headers: ["Opportunity", "Customer", "Reason", "Lost on", "Stage left", "Salesperson", "Expected revenue"],
      preamble: ["Salesperson: all"],
      rows: [["Dog PK crossover", "Acme", "Too expensive", "2026-10-02", "Qualified", "Test Sales", 1000]],
    },
  ],
};

const getCrmReports = crm.getCrmReports as jest.Mock;
const getCrmReport = crm.getCrmReport as jest.Mock;
const fetchTeams = crm.fetchTeams as jest.Mock;
const listUserDirectory = directory.listUserDirectory as jest.Mock;
const getBlob = apiClient.getBlob as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  getCrmReports.mockResolvedValue(REPORTS);
  getCrmReport.mockResolvedValue(DATA);
  fetchTeams.mockResolvedValue([{ id: "t-1", name: "Sales", leader: null, members: [], is_active: true, open_count: 0, open_expected_revenue: "0", won_this_month_count: 0, won_this_month_revenue: "0" }]);
  listUserDirectory.mockResolvedValue([{ id: "u-1", email: "sales@test.com", full_name: "Test Sales", active: true }]);
});

describe("ReportsIndex", () => {
  it("files each report under its section and says what it takes", async () => {
    render(<ReportsIndex />);
    expect(await screen.findByRole("link", { name: /Lost Reasons/ })).toHaveAttribute("href", "/crm/reports/lost-reasons");
    expect(screen.getByRole("link", { name: /Pipeline by Stage/ })).toHaveTextContent("Now · Salesperson · Team");
    expect(screen.getByRole("link", { name: /Lost Reasons/ })).toHaveTextContent("Period · Salesperson · Team");
  });
});

describe("ReportView", () => {
  it("sends the period and the salesperson, shows the sheets, and fetches the PDF inline", async () => {
    render(<ReportView reportKey="lost-reasons" />);
    expect(await screen.findByText("Too expensive")).toBeInTheDocument();

    // Last 90 days by default: both dates are sent.
    const first = getCrmReport.mock.calls[0];
    expect(first[0]).toBe("lost-reasons");
    expect(first[1].date_from).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(first[1].date_to).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(first[1]).not.toHaveProperty("salesperson_id", "u-1");

    // The second sheet is a tab away.
    fireEvent.click(screen.getByRole("tab", { name: "Lost opportunities" }));
    expect(await screen.findByText("Dog PK crossover")).toBeInTheDocument();
    expect(screen.queryByText("All reasons")).not.toBeInTheDocument();

    // Narrow to a salesperson once the directory has loaded.
    const select = screen.getByLabelText("Salesperson");
    await within(select).findByRole("option", { name: "Test Sales" });
    fireEvent.change(select, { target: { value: "u-1" } });
    await waitFor(() => expect(getCrmReport.mock.calls.at(-1)[1].salesperson_id).toBe("u-1"));

    getBlob.mockResolvedValue(new Blob(["%PDF"], { type: "application/pdf" }));
    const open = jest.spyOn(window, "open").mockImplementation(() => null);
    const createObjectURL = jest.fn(() => "blob:report");
    Object.defineProperty(URL, "createObjectURL", { value: createObjectURL, configurable: true });
    Object.defineProperty(URL, "revokeObjectURL", { value: jest.fn(), configurable: true });
    fireEvent.click(screen.getByRole("button", { name: "PDF" }));
    await waitFor(() => expect(getBlob).toHaveBeenCalled());
    const path = getBlob.mock.calls[0][0] as string;
    expect(path.startsWith("/crm/reports/lost-reasons?")).toBe(true);
    expect(path).toContain("format=pdf");
    expect(path).toContain("inline=true");
    expect(path).toContain("salesperson_id=u-1");
    await waitFor(() => expect(open).toHaveBeenCalledWith("blob:report", "_blank", "noopener"));
    open.mockRestore();
  });

  it("hides the period for a snapshot report", async () => {
    render(<ReportView reportKey="pipeline-by-stage" />);
    await screen.findByText("Too expensive");
    expect(screen.queryByLabelText("Period")).not.toBeInTheDocument();
    expect(getCrmReport.mock.calls[0][1].date_from).toBeUndefined();
  });
});
