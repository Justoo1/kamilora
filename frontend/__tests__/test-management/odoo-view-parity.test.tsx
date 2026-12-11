import { render, screen } from "@/test-utils";
import { TestSystemFormContent } from "@/app/(dashboard)/tests/components/TestSystemFormContent";

/**
 * The create page, laid out like the Odoo form the staff use today: the
 * header form above, the record tabs below.
 *
 * Reference: the users' update-list screenshot of the animal header
 * (`_odoo-modules/_rebuild/test_management_system/evidence/live-screenshots/02-animal-header.png`),
 * with the users' removals applied. The staff are used to that page, so the
 * order is pinned as well as the presence: a form with the right fields in a
 * new order is a form they have to relearn.
 */

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn() }),
}));
jest.mock("next/link", () => {
  const Link = ({ children, href }: { children: React.ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  );
  Link.displayName = "Link";
  return Link;
});

// The header form checks the amend-identity right and the "+" buttons check
// theirs, both through the auth context.
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "u1",
        is_admin: false,
        groups: [{ app_name: "test_management", permissions: ["read", "create", "update"] }],
      },
      accessToken: "t",
    },
  }),
}));

const mockSpecies = jest.fn();
jest.mock("@/lib/hr", () => ({
  getSpeciesList: () => mockSpecies(),
  createSpecies: jest.fn(),
}));
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getColonyStatuses: jest.fn(async () => [
    { id: "cs1", name: "Breeder", sequence: 10, is_active: true },
  ]),
  getLocations: jest.fn(async () => [
    { id: "l1", name: "Cage 12", room_id: null, notes: null, is_active: true },
  ]),
  getClientOptions: jest.fn(async () => []),
  createTestSystem: jest.fn(),
}));

/**
 * The live form's fields, in its order: the left column, the right column,
 * then the full-width rows. "Auto generate animal number" is the ID number
 * left blank. Body weight % change and the times dosed and bled are derived,
 * so they appear on the animal's page rather than here.
 */
const LIVE_ORDER = [
  // left column
  "Species *",
  // Back on the form (QA, 2026-10-12: Strains could be configured, never used).
  "Strain",
  "Current Status",
  "ID number",
  "Sex",
  "Date of birth",
  "Date of death",
  "Chip ID",
  // right column
  "Born In House",
  "Maternal Chip ID",
  "Paternal Chip ID",
  // Back on the form (user feedback, 2026-11-18).
  "Date of arrival",
  "Supplier",
  "PO number",
  // full width
  "Additional Notes",
  "Location",
  "Temperament",
];

/** Removed by the users, or not on the live form at all. */
const NOT_ON_THE_FORM = [
  /Protein dosed/i,
  /Surgery attempted/i,
  /^Vendor/,
];

beforeEach(() => {
  mockSpecies.mockResolvedValue([{ id: "s1", name: "Beagle Dog" }]);
});

/** Every field label on the form, in document order. */
function fieldLabels(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll("form label > span:first-child")).map(
    (span) => span.textContent?.trim() ?? "",
  );
}

describe("the create form matches the live Odoo form", () => {
  it("has every field, in the live form's order", async () => {
    const { container } = render(<TestSystemFormContent />);
    await screen.findByLabelText(/Species/);
    expect(fieldLabels(container)).toEqual(LIVE_ORDER);
  });

  it.each(NOT_ON_THE_FORM)("does not show %s", async (label) => {
    render(<TestSystemFormContent />);
    await screen.findByLabelText(/Species/);
    expect(screen.queryByLabelText(label)).not.toBeInTheDocument();
  });

  it("folds nothing away: every field is visible on arrival", async () => {
    // The earlier build hid half the form behind "More details". With the
    // removals there is nothing left worth folding, and Odoo showed it all.
    render(<TestSystemFormContent />);
    await screen.findByLabelText(/Species/);
    expect(screen.queryByText("More details")).not.toBeInTheDocument();
    for (const label of [/Date of death/, /Maternal Chip ID/, /Temperament/]) {
      expect(screen.getByLabelText(label)).toBeVisible();
    }
  });

  it("shows the record tabs below the form, ready to take lines", async () => {
    // Two sections, like the page the animal is read on — and the tabs work
    // before the first save, as Odoo's did. Lines are held and written with
    // the animal.
    render(<TestSystemFormContent />);
    await screen.findByLabelText(/Species/);
    const tabs = screen.getAllByRole("tab").map((t) => t.textContent);
    expect(tabs[0]).toBe("Study Records");
    expect(tabs).toContain("Weight");
    expect(tabs).toContain("Comments");
    expect(screen.getByRole("button", { name: /Add New Line/ })).toBeVisible();
    expect(screen.getByText("Lines added here are saved with the animal.")).toBeVisible();
  });

  it("says how to auto-generate the animal number, in Odoo's words", async () => {
    render(<TestSystemFormContent />);
    expect(
      await screen.findByText("Leave blank to auto-generate the animal number"),
    ).toBeVisible();
  });
});

describe("the species prerequisite", () => {
  it("sends nobody to HR for a species: the + beside Species creates one", async () => {
    mockSpecies.mockResolvedValue([]);
    render(<TestSystemFormContent />);
    await screen.findByLabelText(/Species/);
    expect(screen.queryByRole("link", { name: /add one under HR/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/No species exist yet/)).not.toBeInTheDocument();
  });

  it("does not nag about species when some exist", async () => {
    render(<TestSystemFormContent />);
    await screen.findByLabelText(/Species/);
    expect(screen.queryByText(/No species exist yet/)).not.toBeInTheDocument();
  });
});
