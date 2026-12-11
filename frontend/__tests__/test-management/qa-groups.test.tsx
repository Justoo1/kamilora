import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ReportsIndex } from "@/app/(dashboard)/tests/components/ReportsIndex";
import { ReportView } from "@/app/(dashboard)/tests/components/ReportView";
import { NAV_CONFIGS } from "@/lib/nav-configs";

/**
 * Odoo's group reports (QA round, 2026-10-12): Due Dates is the Vaccination
 * Report Group's and Pain Category is Pain Reporting's. They are cards on the
 * Reports page for those groups only, opening on the same screen as every
 * other report — rows on screen, CSV, Excel and their designed PDFs (Nii,
 * 2026-10-12: not a sidebar entry each over a page with one box on it).
 * Whether this person may open one is the server's answer (`allowed`).
 */

const getReports = jest.fn();
const getReport = jest.fn();
const getBlob = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getReports: () => getReports(),
  getReport: (key: string, filters: unknown) => getReport(key, filters),
  getSpeciesPolicies: async () => [],
}));
jest.mock("@/lib/hr", () => ({ getSpeciesList: async () => [{ id: "s1", name: "Rat" }] }));
jest.mock("@/lib/api-client", () => ({
  apiClient: { getBlob: (path: string) => getBlob(path) },
}));
jest.mock("next/link", () => {
  const Link = ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>;
  Link.displayName = "Link";
  return Link;
});
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: false, groups: [{ app_name: "test_management", permissions: ["read"] }] },
      accessToken: "t",
    },
  }),
}));

function listed({ dueDates = false, pain = false } = {}) {
  return [
    {
      key: "body-weight",
      title: "Body Weight Report",
      description: "Every weighing.",
      filters: { species: true, dates: true, window: false },
      section: "colony",
      allowed: true,
      group: null,
    },
    {
      key: "due-dates",
      title: "Due Dates",
      description: "Vaccinations and physical exams coming due, overdue first.",
      filters: { species: true, dates: false, window: true },
      section: "group",
      allowed: dueDates,
      group: "Vaccination Report Group",
    },
    {
      key: "pain-category",
      title: "Pain Category",
      description: "Animals per species per USDA pain category.",
      filters: { species: true, dates: true, window: false },
      section: "group",
      allowed: pain,
      group: "Pain Reporting group",
    },
  ];
}

const dueSheet = {
  key: "due-dates",
  title: "Due Dates",
  row_count: 1,
  sheets: [
    {
      name: "Due",
      headers: ["ID Number", "Species", "Due", "Date", "Days", "Status"],
      preamble: ["Species: all", "Looking ahead: 14 days, and anything overdue"],
      rows: [["R-1", "Rat", "Vaccination", "2026-09-01", -41, "Overdue"]],
    },
  ],
};

beforeEach(() => {
  jest.clearAllMocks();
  getReports.mockResolvedValue(listed());
  getReport.mockResolvedValue(dueSheet);
  getBlob.mockResolvedValue(new Blob(["x"]));
  global.URL.createObjectURL = jest.fn(() => "blob:x");
  global.URL.revokeObjectURL = jest.fn();
  window.open = jest.fn();
});

it("are not on the sidebar", () => {
  const hrefs = NAV_CONFIGS["test-management"].nav.map((entry) => (entry as { href?: string }).href);
  expect(hrefs).not.toContain("/tests/reports/due-dates");
  expect(hrefs).not.toContain("/tests/reports/pain-category");
});

it("have no cards without their groups", async () => {
  render(<ReportsIndex />);
  await screen.findByRole("region", { name: "Colony" });
  expect(screen.queryByRole("region", { name: "Group reports" })).not.toBeInTheDocument();
});

it("each has a card for its own group, naming the group", async () => {
  getReports.mockResolvedValue(listed({ pain: true }));
  render(<ReportsIndex />);
  const group = within(await screen.findByRole("region", { name: "Group reports" }));
  expect(group.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/tests/reports/pain-category"]);
  expect(group.getByText("Species · Period · Pain Reporting group")).toBeVisible();
});

it("name the group to anyone who opens one by its address without it", async () => {
  render(<ReportView reportKey="due-dates" />);
  expect(await screen.findByText("Due Dates is for the Vaccination Report Group")).toBeVisible();
  expect(screen.queryByRole("button", { name: /PDF|CSV|Excel/ })).not.toBeInTheDocument();
  expect(getReport).not.toHaveBeenCalled();
});

it("Due Dates shows its rows, looks ahead as far as asked, and prints", async () => {
  getReports.mockResolvedValue(listed({ dueDates: true }));
  render(<ReportView reportKey="due-dates" />);
  const table = within(await screen.findByRole("table"));
  expect(table.getByText("R-1")).toBeVisible();
  expect(table.getByText("Overdue")).toBeVisible();
  expect(screen.getByLabelText("Look ahead (days)")).toHaveValue(14);
  expect(screen.getByLabelText("Species")).toBeVisible();
  expect(screen.queryByLabelText("Period")).not.toBeInTheDocument();
  expect(getReport).toHaveBeenLastCalledWith("due-dates", expect.objectContaining({ within_days: 14 }));

  fireEvent.change(screen.getByLabelText("Look ahead (days)"), { target: { value: "30" } });
  await waitFor(() =>
    expect(getReport).toHaveBeenLastCalledWith("due-dates", expect.objectContaining({ within_days: 30 })),
  );
  fireEvent.click(screen.getByRole("button", { name: "PDF" }));
  await waitFor(() =>
    expect(getBlob).toHaveBeenCalledWith("/test_management/reports/due-dates?within_days=30&format=pdf&inline=true"),
  );
  expect(screen.getByRole("button", { name: "Excel" })).toBeEnabled();
});

it("refuses a look-ahead past a year without asking the server", async () => {
  getReports.mockResolvedValue(listed({ dueDates: true }));
  render(<ReportView reportKey="due-dates" />);
  await screen.findByRole("table");
  fireEvent.change(screen.getByLabelText("Look ahead (days)"), { target: { value: "400" } });
  expect(screen.getByText("Look ahead is 0 to 365 days.")).toBeVisible();
  expect(screen.getByRole("button", { name: "PDF" })).toBeDisabled();
  expect(getReport).not.toHaveBeenCalledWith("due-dates", expect.objectContaining({ within_days: 400 }));
});

it("Pain Category takes the period, not a look-ahead", async () => {
  getReports.mockResolvedValue(listed({ pain: true }));
  render(<ReportView reportKey="pain-category" />);
  await screen.findByRole("heading", { name: "Pain Category" });
  expect(screen.getByLabelText("Period")).toBeVisible();
  expect(screen.queryByLabelText("Look ahead (days)")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Period"), { target: { value: "all" } });
  await waitFor(() =>
    expect(getReport).toHaveBeenLastCalledWith("pain-category", {
      species_id: undefined,
      date_from: undefined,
      date_to: undefined,
    }),
  );
});
