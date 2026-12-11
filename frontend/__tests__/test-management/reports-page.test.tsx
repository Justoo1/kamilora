import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ReportsIndex } from "@/app/(dashboard)/tests/components/ReportsIndex";
import { ReportView } from "@/app/(dashboard)/tests/components/ReportView";
import ReportsPage from "@/app/(dashboard)/tests/reports/page";
import { NAV_CONFIGS } from "@/lib/nav-configs";

/**
 * The Reports page the users asked for (the users' update list, 2026-09-14), as cards
 * (Nii, 2026-10-12): a card per report, in sections, each opening the report
 * on its own page — a species and a date range, the rows on screen, and the
 * same rows as CSV, Excel or PDF. Odoo's two group reports: qa-groups.
 */

const getReports = jest.fn();
const getReport = jest.fn();
const getBlob = jest.fn();
const mockRedirect = jest.fn((url: string) => {
  throw new Error(`redirect ${url}`);
});

jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getReports: () => getReports(),
  getReport: (key: string, filters: unknown) => getReport(key, filters),
  getSpeciesPolicies: async () => [
    { id: "p1", species_id: "s2", species: { id: "s2", name: "Callithrix jacchus" }, display_name: "Marmoset", weight_unit: "grams" },
  ],
}));
jest.mock("@/lib/hr", () => ({
  getSpeciesList: async () => [
    { id: "s1", name: "Beagle Dog" },
    { id: "s2", name: "Callithrix jacchus" },
  ],
}));
jest.mock("@/lib/api-client", () => ({
  apiClient: { getBlob: (path: string) => getBlob(path) },
}));
jest.mock("next/navigation", () => ({ redirect: (url: string) => mockRedirect(url) }));
jest.mock("next/link", () => {
  const Link = ({ children, href, className }: { children: React.ReactNode; href: string; className?: string }) => (
    <a href={href} className={className}>
      {children}
    </a>
  );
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

const dated = { species: true, dates: true, window: false };
const report = (key: string, title: string, section: string, extra = {}) => ({
  key,
  title,
  description: `${title}, described.`,
  filters: dated,
  section,
  allowed: true,
  group: null,
  ...extra,
});

const bodyWeight = {
  key: "body-weight",
  title: "Body Weight Report",
  row_count: 2,
  sheets: [
    {
      name: "Weighings",
      headers: ["Date", "ID Number", "Species", "Sex", "Weight (g)", "Weight (kg)", "Change (g)", "Change %"],
      preamble: ["Species: all", "Dates: all"],
      rows: [
        ["2026-01-10", "M-1", "Marmoset", "Male", 400, 0.4, null, null],
        ["2026-02-10", "M-1", "Marmoset", "Male", 440, 0.44, 40, 10],
      ],
    },
    {
      name: "By date",
      headers: ["ID Number", "Species", "Unit", "2026-01-10", "2026-02-10"],
      preamble: ["Species: all", "Dates: all"],
      rows: [["M-1", "Marmoset", "g", 400, 440]],
    },
  ],
};

beforeEach(() => {
  jest.clearAllMocks();
  getReports.mockResolvedValue([
    report("body-weight", "Body Weight Report", "colony"),
    report("deaths", "Death Records", "colony"),
    report("census", "Colony Census", "colony", { filters: { species: true, dates: false, window: false } }),
    report("worming", "Worming Report", "health"),
    report("due-dates", "Due Dates", "group", {
      filters: { species: true, dates: false, window: true },
      allowed: false,
      group: "Vaccination Report Group",
    }),
  ]);
  getReport.mockResolvedValue(bodyWeight);
  getBlob.mockResolvedValue(new Blob(["x"]));
  global.URL.createObjectURL = jest.fn(() => "blob:x");
  global.URL.revokeObjectURL = jest.fn();
});

it("is one Reports entry on the menu", () => {
  const reports = NAV_CONFIGS["test-management"].nav.find((n) => n.label === "Reports");
  expect(reports?.type).toBe("link");
  expect((reports as { href: string }).href).toBe("/tests/reports");
});

// ── The cards ────────────────────────────────────────────────────────────────

it("files a card per report under its section, each opening the report's page", async () => {
  render(<ReportsIndex />);
  const colony = within(await screen.findByRole("region", { name: "Colony" }));
  expect(colony.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([
    "/tests/reports/body-weight",
    "/tests/reports/deaths",
    "/tests/reports/census",
  ]);
  expect(colony.getByText("Body Weight Report, described.")).toBeVisible();
  // What each asks for, so the census reads as today's.
  expect(colony.getByText("Species · Today")).toBeVisible();
  const health = within(screen.getByRole("region", { name: "Health records" }));
  expect(health.getByRole("link", { name: /Worming Report/ })).toHaveAttribute("href", "/tests/reports/worming");
});

it("leaves out a report this person may not open, and its section with it", async () => {
  render(<ReportsIndex />);
  await screen.findByRole("region", { name: "Colony" });
  expect(screen.queryByText("Due Dates")).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Group reports" })).not.toBeInTheDocument();
});

it("sends the picker's old addresses to the report's page", async () => {
  await expect(ReportsPage({ searchParams: Promise.resolve({ report: "census" }) })).rejects.toThrow(
    "redirect /tests/reports/census",
  );
  await expect(ReportsPage({ searchParams: Promise.resolve({}) })).resolves.toBeTruthy();
});

// ── One report ───────────────────────────────────────────────────────────────

it("shows the report under its own title, with the way back, and previews it", async () => {
  render(<ReportView reportKey="body-weight" />);
  expect(await screen.findByRole("heading", { name: "Body Weight Report" })).toBeVisible();
  expect(screen.getByRole("link", { name: "Reports" })).toHaveAttribute("href", "/tests/reports");
  expect(screen.queryByLabelText("Report")).not.toBeInTheDocument();
  const table = within(await screen.findByRole("table"));
  expect(table.getAllByRole("columnheader").map((th) => th.textContent)).toEqual([
    "Date", "ID Number", "Species", "Sex", "Weight (g)", "Weight (kg)", "Change (g)", "Change %",
  ]);
  // Dates follow the user's date format; numbers are numbers; blanks are dashes.
  expect(table.getByText("01/10/2026")).toBeVisible();
  expect(table.getByText("0.44")).toBeVisible();
  expect(table.getAllByText("—")).toHaveLength(2);
  expect(screen.getByText("2 rows")).toBeVisible();
  expect(screen.getByText("Species: all · Dates: all")).toBeVisible();
});

it("says so when the address names no report", async () => {
  render(<ReportView reportKey="no-such-report" />);
  expect(await screen.findByText("There is no such report")).toBeVisible();
  expect(getReport).not.toHaveBeenCalled();
});

it("shows the body-weight matrix on its own sheet, with a day per column", async () => {
  render(<ReportView reportKey="body-weight" />);
  await screen.findByRole("table");
  fireEvent.click(screen.getByRole("tab", { name: "By date" }));
  const headers = within(screen.getByRole("table")).getAllByRole("columnheader").map((th) => th.textContent);
  expect(headers).toEqual(["ID Number", "Species", "Unit", "01/10/2026", "02/10/2026"]);
});

it("names species the way this module does and sends the filters", async () => {
  render(<ReportView reportKey="body-weight" />);
  const speciesPicker = (await screen.findByLabelText("Species")) as HTMLSelectElement;
  await waitFor(() =>
    expect(Array.from(speciesPicker.options).map((o) => o.textContent)).toEqual([
      "All species",
      "Beagle Dog",
      "Marmoset",
    ]),
  );
  fireEvent.change(speciesPicker, { target: { value: "s2" } });
  fireEvent.change(screen.getByLabelText("Period"), { target: { value: "custom" } });
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-01-01" } });
  fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-03-31" } });
  await waitFor(() =>
    expect(getReport).toHaveBeenLastCalledWith("body-weight", {
      species_id: "s2",
      date_from: "2026-01-01",
      date_to: "2026-03-31",
    }),
  );
});

it("refuses an end date before the start without asking the server", async () => {
  render(<ReportView reportKey="body-weight" />);
  await screen.findByRole("table");
  fireEvent.change(screen.getByLabelText("Period"), { target: { value: "custom" } });
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-06-01" } });
  fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-01-01" } });
  expect(await screen.findByText("The end date is before the start date.")).toBeVisible();
  expect(screen.getByRole("button", { name: "PDF" })).toBeDisabled();
  expect(getReport).not.toHaveBeenCalledWith(
    "body-weight",
    expect.objectContaining({ date_from: "2026-06-01", date_to: "2026-01-01" }),
  );
});

it("takes the same report away as Excel, and opens the PDF in a tab", async () => {
  const open = jest.spyOn(window, "open").mockImplementation(() => null);
  render(<ReportView reportKey="body-weight" />);
  await screen.findByRole("table");
  fireEvent.change(screen.getByLabelText("Species"), { target: { value: "s1" } });
  fireEvent.change(screen.getByLabelText("Period"), { target: { value: "all" } });

  fireEvent.click(screen.getByRole("button", { name: "Excel" }));
  await waitFor(() =>
    expect(getBlob).toHaveBeenCalledWith("/test_management/reports/body-weight?species_id=s1&format=xlsx"),
  );
  expect(URL.createObjectURL).toHaveBeenCalled();

  fireEvent.click(screen.getByRole("button", { name: "PDF" }));
  await waitFor(() =>
    expect(getBlob).toHaveBeenCalledWith(
      "/test_management/reports/body-weight?species_id=s1&format=pdf&inline=true",
    ),
  );
  await waitFor(() => expect(open).toHaveBeenCalledWith("blob:x", "_blank", "noopener"));
  open.mockRestore();
});

it("says so when nothing matches", async () => {
  getReport.mockResolvedValue({
    key: "deaths",
    title: "Death Records",
    row_count: 0,
    sheets: [{ name: "Deaths", headers: ["Date of Death", "ID Number"], preamble: ["Species: all", "Dates: all"], rows: [] }],
  });
  render(<ReportView reportKey="deaths" />);
  expect(await screen.findByText("Nothing to report")).toBeVisible();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});

it("hides the dates where they do not apply", async () => {
  getReport.mockResolvedValue({
    key: "census",
    title: "Colony Census",
    row_count: 1,
    sheets: [{ name: "By species", headers: ["Species", "Alive"], preamble: ["Species: all"], rows: [["Marmoset", 2]] }],
  });
  render(<ReportView reportKey="census" />);
  await screen.findByRole("table");
  expect(screen.queryByLabelText("Period")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("From")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Look ahead (days)")).not.toBeInTheDocument();
  expect(getReport).toHaveBeenLastCalledWith("census", { species_id: undefined, date_from: undefined, date_to: undefined });
});

it("opens on the last 30 days, so a dated report is a screen wide", async () => {
  render(<ReportView reportKey="body-weight" />);
  await screen.findByRole("table");
  const last = getReport.mock.calls.at(-1)![1] as { date_from?: string; date_to?: string };
  expect(last.date_to).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  expect(last.date_from).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  const span = (new Date(last.date_to!).getTime() - new Date(last.date_from!).getTime()) / 86_400_000;
  expect(span).toBe(30);
  expect(screen.queryByLabelText("From")).not.toBeInTheDocument();
});

it("shows twenty-five rows at a time, with the pager beside the count", async () => {
  const rows = Array.from({ length: 120 }, (_, i) => [`2026-01-${String((i % 28) + 1).padStart(2, "0")}`, `M-${i + 1}`]);
  getReport.mockResolvedValue({
    key: "deaths",
    title: "Death Records",
    row_count: 120,
    sheets: [{ name: "Deaths", headers: ["Date of Death", "ID Number"], preamble: ["Species: all", "Dates: all"], rows }],
  });
  render(<ReportView reportKey="deaths" />);
  const table = within(await screen.findByRole("table"));
  expect(table.getAllByRole("row")).toHaveLength(26); // header + 25
  expect(screen.getByText(/Rows 1–25 of 120/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();

  for (let i = 0; i < 4; i += 1) fireEvent.click(screen.getByRole("button", { name: "Next" }));
  expect(screen.getByText(/Rows 101–120 of 120/)).toBeVisible();
  expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(21);
  expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
});

it("writes the dates above the table in the company's format", async () => {
  // The file keeps ISO; on screen every cell was already 01/10/2026 and the
  // line above them read 2026-07-14 (how-to dry run, 2026-10-12).
  getReport.mockResolvedValue({
    ...bodyWeight,
    sheets: [{ ...bodyWeight.sheets[0], preamble: ["Species: Marmoset", "Dates: 2026-07-14 to 2026-10-12"] }],
  });
  render(<ReportView reportKey="body-weight" />);
  expect(await screen.findByText(/Dates: 07\/14\/2026 to 10\/12\/2026/)).toBeVisible();
  expect(screen.queryByText(/2026-07-14/)).not.toBeInTheDocument();
});
