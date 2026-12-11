import { fireEvent, render, screen, within } from "@/test-utils";
import { TestSystemListContent } from "@/app/(dashboard)/tests/components/TestSystemListContent";
import { RecordsTab } from "@/app/(dashboard)/tests/components/RecordsTab";
import { NAV_CONFIGS, type NavGroup, type NavGroupChild } from "@/lib/nav-configs";

/**
 * The users' list of changes (the users' update list, 2026-09-14) that land outside the
 * animal's header and tab strip: the list of animals, the Worming and Fecal
 * tabs, dates in the record tables, and the Reports menu.
 *
 * No settings provider is mounted in a test, so dates use the company default
 * (MM/DD/YYYY). The assertions are that the formatter runs and the raw ISO
 * value is not what's printed.
 */

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: mockPush }),
}));
jest.mock("next/link", () => {
  const Link = ({ children, href }: { children: React.ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  );
  Link.displayName = "Link";
  return Link;
});

const mockUseAuth = jest.fn(() => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [
        { app_name: "test_management", permissions: ["read", "create", "update"] },
      ],
    },
    accessToken: "t",
  },
}));
jest.mock("@/context/auth-context", () => ({ useAuth: () => mockUseAuth() }));

const mockFecalList = jest.fn();
const mockWormingList = jest.fn();

jest.mock("@/lib/test-management", () => {
  const actual = jest.requireActual("@/lib/test-management");
  return {
    ...actual,
    getTestSystems: async () => ({
      items: [
        {
          id: "a1",
          name: "M2519",
          species: { id: "s1", name: "Marmoset" },
          strain: null,
          sex: "male",
          date_of_birth: "2024-03-06",
          date_of_arrival: null,
          date_of_death: null,
          chip_id: null,
          is_active: true,
          status: { id: "cs1", name: "Stock" },
          location: { id: "l1", name: "143-1" },
          age_years: 2,
          age_months: 1,
          current_weight_grams: "469.3",
          body_weight_percent_change: null,
          is_alive: true,
          is_available: true,
          unavailable_reason: null,
        },
      ],
      total: 1,
      page: 1,
      size: 25,
    }),
    fecalTests: { list: () => mockFecalList(), create: jest.fn() },
    wormings: { list: () => mockWormingList(), create: jest.fn() },
    getLocations: async () => [],
    getSpeciesPolicies: async () => [],
  };
});

beforeEach(() => {
  mockFecalList.mockResolvedValue([
    { id: "f1", test_system_id: "a1", tested_on: "2026-08-20", result: "positive", comments: null },
    // A result brought in from Odoo, before Positive / Negative.
    { id: "f2", test_system_id: "a1", tested_on: "2026-07-01", result: "Normal", comments: null },
  ]);
  mockWormingList.mockResolvedValue([
    {
      id: "w1",
      test_system_id: "a1",
      wormed_on: "2026-01-10",
      duration_count: 3,
      duration_unit: "months",
      medication: "Panacur",
      comment: null,
      performed_by: null,
      next_due_on: "2026-04-10",
    },
  ]);
});

describe("the list of animals", () => {
  async function renderList() {
    render(<TestSystemListContent />);
    return within(await screen.findByRole("table"));
  }

  it("offers Needs attention as a filter and a Next due column", async () => {
    const table = await renderList();
    expect(table.getByRole("columnheader", { name: /^Next due/ })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Needs attention" }));
    expect(await screen.findByRole("table")).toBeVisible();
  });

  it("opens the animal from anywhere on its row", async () => {
    const table = await renderList();
    const cell = table.getAllByRole("cell")[1]; // the weight, not the ID link
    fireEvent.click(cell);
    expect(mockPush).toHaveBeenCalledWith(expect.stringMatching(/^\/tests\/test-systems\//));
  });

  it("shows the columns staff asked to keep, and no others", async () => {
    const table = await renderList();
    // Each heading sorts on click, which adds ", sort ascending" for a screen reader.
    const headers = table
      .getAllByRole("columnheader")
      .map((th) => th.textContent?.replace(/, sort (ascending|descending)$/, ""));
    // User feedback, 2026-11-19: the rest is on the animal's page.
    expect(headers).toEqual([
      "ID Number",
      "Current Weight",
      "Species",
      "Date of Birth",
      "Age in years",
      "Sex",
      "Availability",
      "Next due",
    ]);
  });

  it("shifts the weight left, with its unit, so it stops running into the date of birth", async () => {
    const table = await renderList();
    const cell = table.getByText("0.47 kg");
    expect(cell).toBeVisible();
    // Exact token: "text-right" is what pushed the weights into the next column.
    expect(cell.closest("td")!.className.split(/\s+/)).not.toContain("text-right");
    expect(
      table.getByRole("columnheader", { name: /^Current Weight/ }).className.split(/\s+/),
    ).not.toContain("text-right");
  });

  it("prints the date of birth through the date formatter and the age in Odoo's words", async () => {
    const table = await renderList();
    expect(table.getByText("03/06/2024")).toBeVisible();
    expect(table.queryByText("2024-03-06")).not.toBeInTheDocument();
    expect(table.getByText("2 yrs 1 mths")).toBeVisible();
  });
});

describe("the Fecal tab", () => {
  it("offers Positive and Negative, and nothing else", async () => {
    render(<RecordsTab testSystemId="a1" kind="fecal" />);
    fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
    const result = screen.getByLabelText(/Result/) as HTMLSelectElement;
    // The option list, not the displayed value: a jsdom <select> whose value
    // matches no option shows the first one, which would pass against a bug.
    const options = Array.from(result.options)
      .map((o) => o.value)
      .filter(Boolean);
    expect(options).toEqual(["positive", "negative"]);
  });

  it("shows a result by its label, and an older free-text one as written", async () => {
    render(<RecordsTab testSystemId="a1" kind="fecal" />);
    const table = within(await screen.findByRole("table"));
    expect(table.getByText("Positive")).toBeVisible();
    expect(table.getByText("Normal")).toBeVisible();
  });

  it("prints its dates through the date formatter", async () => {
    render(<RecordsTab testSystemId="a1" kind="fecal" />);
    const table = within(await screen.findByRole("table"));
    expect(table.getByText("08/20/2026")).toBeVisible();
    expect(table.queryByText("2026-08-20")).not.toBeInTheDocument();
  });
});

describe("the Worming tab", () => {
  it("no longer shows a next worming date", async () => {
    // The row HAS a next_due_on, so the column's absence is the page leaving
    // it out rather than a blank value being skipped.
    render(<RecordsTab testSystemId="a1" kind="wormings" />);
    const table = within(await screen.findByRole("table"));
    // The unlabelled last header is the edit/delete column.
    const headers = table
      .getAllByRole("columnheader")
      .map((th) => th.textContent)
      .filter(Boolean);
    expect(headers).toEqual(["Date", "Duration", "Medication", "Comment"]);
    expect(table.queryByText("04/10/2026")).not.toBeInTheDocument();
  });
});

describe("the Reports menu", () => {
  const isGroup = (c: NavGroupChild): c is NavGroup => c.type === "group";

  it("is one Reports page; Odoo's two group reports are in its picker, not beside it", () => {
    // Read from the config, not the rendered sidebar: a collapsed group renders
    // no children, so "not on screen" would pass whatever the menu held.
    const reports = NAV_CONFIGS["test-management"].nav.find((entry) => entry.label === "Reports");
    expect(reports).toBeDefined();
    expect(reports!.type).toBe("link");
    expect((reports as { href: string }).href).toBe("/tests/reports");
    const hrefs = NAV_CONFIGS["test-management"].nav.flatMap((entry) =>
      isGroup(entry as NavGroupChild) ? (entry as NavGroup).children.map((c) => (isGroup(c) ? c.label : c.href)) : [(entry as { href?: string }).href ?? ""],
    );
    // A sidebar entry each crowded the menu (Nii, 2026-10-12): qa-groups.
    expect(hrefs.filter((href) => href.startsWith("/tests/reports"))).toEqual(["/tests/reports"]);
  });
});
