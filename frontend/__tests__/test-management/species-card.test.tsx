import { render, screen, within } from "@/test-utils";
import { OverviewContent } from "@/app/(dashboard)/tests/components/OverviewContent";
import type { SpeciesBoardRow } from "@/lib/test-management";

/**
 * The species card, which is Odoo's dashboard kanban.
 *
 * Its grid is three rows — Available / Male / Female — each with a count AND a
 * weight range. The count alone is half the card: a study director picking
 * animals for a 10–12 kg protocol needs to know whether the eleven available
 * males are the right size.
 */

jest.mock("next/link", () => {
  const Link = ({
    children,
    href,
    className,
  }: {
    children: React.ReactNode;
    href: string;
    className?: string;
  }) => (
    <a href={href} className={className}>
      {children}
    </a>
  );
  Link.displayName = "Link";
  return Link;
});

const mockBoard = jest.fn();
const mockDue = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: false, groups: [{ app_name: "test_management", permissions: ["read", "create"] }] },
      accessToken: "t",
    },
  }),
}));
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getSpeciesBoard: () => mockBoard(),
  getDueItems: () => mockDue(),
}));

const ROW: SpeciesBoardRow = {
  species_id: "s1",
  species_name: "Beagle Dog",
  weight_unit: "kilograms",
  total: 12,
  alive: 11,
  available: 8,
  male: 6,
  female: 5,
  num_of_female: 5,
  available_male: 5,
  available_female: 3,
  min_weight_grams: "9000",
  max_weight_grams: "14500",
  male_min_weight_grams: "11000",
  male_max_weight_grams: "14500",
  female_min_weight_grams: "9000",
  female_max_weight_grams: "10500",
  unweighed: 2,
  male_unweighed: 0,
  female_unweighed: 2,
  has_policy: true,
};

beforeEach(() => {
  mockDue.mockResolvedValue([]);
});

async function renderBoard(row: Partial<SpeciesBoardRow> = {}) {
  mockBoard.mockResolvedValue([{ ...ROW, ...row }]);
  render(<OverviewContent />);
  return await screen.findByText("Beagle Dog");
}

describe("the species card", () => {
  it("shows a weight range for each of total, male and female", async () => {
    await renderBoard();
    const table = screen.getByRole("table");
    // Each range belongs to its own row — asserting the numbers exist
    // somewhere would pass with all three showing the overall range, which is
    // the bug this replaced.
    const rows = within(table).getAllByRole("row");
    const byLabel = (label: string) =>
      rows.find((r) => within(r).queryByText(label));

    expect(within(byLabel("Available")!).getByText("9.00 – 14.50")).toBeVisible();
    expect(within(byLabel("Male")!).getByText("11.00 – 14.50")).toBeVisible();
    expect(within(byLabel("Female")!).getByText("9.00 – 10.50")).toBeVisible();
  });

  it("shows the available count per sex beside its range", async () => {
    await renderBoard();
    const table = screen.getByRole("table");
    const rows = within(table).getAllByRole("row");
    const male = rows.find((r) => within(r).queryByText("Male"))!;
    expect(within(male).getByText("5")).toBeVisible();
  });

  it("shows a dash, not a range of zeros, where nothing is weighed", async () => {
    await renderBoard({
      female_min_weight_grams: null,
      female_max_weight_grams: null,
    });
    const rows = within(screen.getByRole("table")).getAllByRole("row");
    const female = rows.find((r) => within(r).queryByText("Female"))!;
    expect(within(female).getByText("—")).toBeVisible();
  });

  it("keeps the weight range column when nothing in the species is weighed", async () => {
    // Hidden for two days (Nii, 2026-11-08); back for good with the count of
    // the unweighed behind each dash (Nii, 2026-11-10).
    await renderBoard({
      min_weight_grams: null,
      max_weight_grams: null,
      male_min_weight_grams: null,
      male_max_weight_grams: null,
      female_min_weight_grams: null,
      female_max_weight_grams: null,
      unweighed: 8,
      male_unweighed: 5,
      female_unweighed: 3,
    });
    const table = screen.getByRole("table");
    expect(within(table).getByText(/Weight range/)).toBeVisible();
    expect(within(table).getAllByText("—")).toHaveLength(3);
    expect(within(table).getByLabelText("8 of 8 not weighed")).toBeVisible();
  });

  it("says on hover how many of the group the range leaves out", async () => {
    // Two of the eight available were never weighed, so the 9.00 – 14.50 is
    // of the other six; every male was weighed. An unweighed animal is left
    // out of the range, never counted as 0 kg (the addon's "0 – 14.50").
    await renderBoard();
    const rows = within(screen.getByRole("table")).getAllByRole("row");
    const available = rows.find((r) => within(r).queryByText("Available"))!;
    const male = rows.find((r) => within(r).queryByText("Male"))!;
    expect(within(available).getByLabelText("2 of 8 not weighed")).toHaveTextContent(
      "9.00 – 14.50",
    );
    expect(within(male).getByLabelText("All 5 weighed")).toHaveTextContent("11.00 – 14.50");
  });

  it("has nothing to say about an empty group", async () => {
    await renderBoard({
      available_female: 0,
      female_min_weight_grams: null,
      female_max_weight_grams: null,
      female_unweighed: 0,
    });
    const rows = within(screen.getByRole("table")).getAllByRole("row");
    const female = rows.find((r) => within(r).queryByText("Female"))!;
    expect(within(female).getByText("—")).toBeVisible();
    expect(within(female).queryByLabelText(/weighed/)).not.toBeInTheDocument();
  });

  it("collapses a single weighed animal to one figure", async () => {
    await renderBoard({
      male_min_weight_grams: "12000",
      male_max_weight_grams: "12000",
    });
    const rows = within(screen.getByRole("table")).getAllByRole("row");
    const male = rows.find((r) => within(r).queryByText("Male"))!;
    expect(within(male).getByText("12.00")).toBeVisible();
    expect(within(male).queryByText("12.00 – 12.00")).not.toBeInTheDocument();
  });

  it("links each row to the list it is counting", async () => {
    await renderBoard();
    const male = screen.getByRole("link", { name: "Male" });
    expect(male).toHaveAttribute(
      "href",
      "/tests/test-systems?species_id=s1&scope=available&sex=male",
    );
  });

  it("opens the species' records from anywhere on the card", async () => {
    // The name link stretches over the card through its ::after, so clicking
    // the card is clicking it. jsdom cannot click a pseudo-element; the
    // classes that make the stretch are what can be checked here.
    const name = await renderBoard();
    expect(name).toHaveAttribute("href", "/tests/test-systems?species_id=s1");
    expect(name).toHaveClass("after:absolute", "after:inset-0");
    expect(name.closest("div.rounded-xl")).toHaveClass("relative");
  });

  it("keeps Detail and the filtered rows clickable above the card", async () => {
    await renderBoard();
    const detail = screen.getByRole("link", { name: "Detail" });
    expect(detail).toHaveAttribute("href", "/tests/test-systems?species_id=s1");
    expect(detail).toHaveClass("relative", "z-10");
    for (const label of ["Available", "Male", "Female"]) {
      expect(screen.getByRole("link", { name: label })).toHaveClass("relative", "z-10");
    }
  });

  it("flags a species with no rest policy, and says where to fix it", async () => {
    await renderBoard({ has_policy: false });
    expect(await screen.findByText(/1 species has/)).toBeVisible();
    const banner = screen.getByRole("link", { name: /no rest period/ });
    expect(banner).toHaveAttribute("href", "/tests/config#species-policies");
    expect(banner).toHaveTextContent(/Species Policies/);
  });

  it("says nothing about policies when every species has one", async () => {
    await renderBoard({ has_policy: true });
    await screen.findByText("Beagle Dog");
    expect(screen.queryByText(/no rest period/)).not.toBeInTheDocument();
  });
});
