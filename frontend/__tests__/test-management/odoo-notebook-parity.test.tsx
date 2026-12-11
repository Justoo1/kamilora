import { fireEvent, render, screen, within } from "@/test-utils";
import { TestSystemDetailContent } from "@/app/(dashboard)/tests/components/TestSystemDetailContent";
import type { TestSystem } from "@/lib/test-management";

/**
 * The animal's page, laid out like the legacy Odoo page the staff use today.
 *
 * Reference: the users' update-list screenshots in
 * `_odoo-modules/_rebuild/test_management_system/evidence/live-screenshots/`
 * (02 is the header, 06 the end of the tab strip), with the users' changes
 * applied:
 *
 * - Since 2026-11-18 the record tabs from Body Temperature to Dental are one
 *   read-only Veterinary Care tab: they are entered in Veterinary Care.
 * - Notable Events moves to straight after Veterinary Treatment.
 * - Implant is removed.
 * - Protein dosed, surgery attempted and the body weight % under the chip ID
 *   are removed. Date of arrival, supplier and PO number are shown again
 *   (user feedback, 2026-11-18).
 * - Vaccinations is shown, after Worming (Nii, 2026-10-06): the spec dropped
 *   the vaccine report, not the tab.
 *
 * Order is pinned as well as presence. The staff find things by where they
 * are, so a page with every field in a new place is a page they have to
 * relearn.
 */

jest.mock("next/link", () => {
  const Link = ({ children, href }: { children: React.ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  );
  Link.displayName = "Link";
  return Link;
});

jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: () => <div data-testid="chatter" />,
}));

const mockUseAuth = jest.fn(() => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [
        { app_name: "test_management", permissions: ["read", "create", "update"] },
        // Whoever records here was given Veterinary User with it (2026-11-18).
        { app_name: "veterinary", permissions: ["read", "create", "update", "record"] },
      ],
    },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
}));
jest.mock("@/context/auth-context", () => ({ useAuth: () => mockUseAuth() }));

const ANIMAL: TestSystem = {
  id: "a1",
  name: "M2519",
  species: { id: "s1", name: "Marmoset" },
  strain: { id: "st1", name: "Common" },
  sex: "male",
  date_of_birth: "2024-03-06",
  date_of_arrival: "2024-04-01",
  date_of_death: null,
  chip_id: "956000016208358",
  is_active: true,
  age_years: 2,
  age_months: 1,
  current_weight_grams: "469.3",
  is_alive: true,
  is_available: true,
  unavailable_reason: null,
  vendor: { id: "v1", name: "Marshall BioResources" },
  po_number: "PO-00417",
  status: { id: "cs1", name: "Stock" },
  location: { id: "l1", name: "143-1" },
  weight_unit: "grams",
  body_weight_percent_change: "2.40",
  maternal_chip_id: "F2393",
  paternal_chip_id: "M2273",
  born_in_house: true,
  times_bled: 3,
  is_protein_dosed: "no",
  is_surgery_attempted: "no",
  temperament: "Calm",
  additional_notes: "Twin - Eyes Open",
  times_dosed: 2,
  highest_pain_category: "c",
  last_physical_on: "2026-01-10",
  physical_due_on: "2027-01-10",
  next_vaccination_due_on: "2027-01-01",
  next_due_on: null,
  next_due_label: null,
};

jest.mock("@/lib/test-management", () => {
  const actual = jest.requireActual("@/lib/test-management");
  const empty = { list: async () => [], create: async () => ({}) };
  return {
    ...actual,
    getTestSystem: async () => ANIMAL_REF.current,
    getSpeciesPolicies: async () => [],
    weights: empty,
    temperatures: empty,
    studyAssignments: empty,
    vaccinations: empty,
    physicalExams: empty,
    dentalRecords: empty,
    bloodWork: empty,
    wormings: empty,
    tbTests: empty,
    fecalTests: empty,
    procedures: empty,
    supplementations: empty,
    veterinaryTreatments: empty,
    birthRecords: empty,
    cageMovements: empty,
    notableEvents: empty,
    getExamParts: async () => [],
    getLocations: async () => [],
    getColonyStatuses: async () => [],
  };
});

jest.mock("@/lib/attachments", () => ({
  ...jest.requireActual("@/lib/attachments"),
  listAttachments: jest.fn(async () => [
    {
      id: "f1",
      res_model: "tms.test_system",
      res_id: "a1",
      file_name: "Health cert.pdf",
      content_type: "application/pdf",
      size_bytes: 2048,
      uploaded_by: null,
      created_at: "2026-11-13T10:00:00Z",
    },
  ]),
}));

// Indirection so the module factory (hoisted above the consts) can still reach
// the fixture.
const ANIMAL_REF = { current: ANIMAL };

/** The live tab strip, with the users' changes applied, in order. */
const LIVE_TABS = [
  "Study Records",
  "Weight",
  // Fourteen tabs until 2026-11-18, from Body Temperature to Dental: entered
  // in Veterinary Care now, and read here in one.
  "Veterinary Care",
  "Comments",
  // Not an Odoo tab: the files its paperclip held (Nii, 2026-11-13).
  "Attachments",
];

/** What the Veterinary Care tab lists, in the order the tabs used to run. */
const VETERINARY_RECORDS = [
  "Body Temperature",
  "Blood Collection",
  "Worming",
  "Vaccinations",
  "TB Testing",
  "Fecal",
  "Procedures",
  "Supplementation",
  "Veterinary Treatment",
  "Notable Events",
  "Birth Records",
  "Cage Movements",
  "Physical",
  "Dental",
];

async function renderPage() {
  render(<TestSystemDetailContent id="a1" />);
  return screen.findByRole("tablist", { name: "Record tabs" });
}

/** The labels of one header column, top to bottom. */
function columnLabels(testId: string): string[] {
  return Array.from(screen.getByTestId(testId).querySelectorAll("dt")).map(
    (dt) => dt.textContent ?? "",
  );
}

describe("the tab strip", () => {
  it("has the live tabs, in order, and nothing else", async () => {
    // One exact list rather than a check per tab: a renamed tab, a missing one
    // and one in the wrong place all fail it.
    const strip = await renderPage();
    const tabs = within(strip).getAllByRole("tab").map((t) => t.textContent);
    expect(tabs).toEqual(LIVE_TABS);
  });

  it("lists every veterinary record under Veterinary Care, in the old order", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("tab", { name: "Veterinary Care" }));
    const types = await screen.findByRole("tablist", { name: "Record types" });
    const labels = within(types).getAllByRole("tab").map((t) => t.textContent);
    expect(labels).toEqual(VETERINARY_RECORDS);
    // The one move the users asked for (the users' update list) still holds.
    expect(labels[labels.indexOf("Veterinary Treatment") + 1]).toBe("Notable Events");
  });

  it("shows those records read-only, with a way through to Veterinary Care", async () => {
    // Whatever the reader holds here: the fixture can create and update, and
    // added lines on every one of these tabs before.
    await renderPage();
    fireEvent.click(screen.getByRole("tab", { name: "Veterinary Care" }));
    const types = await screen.findByRole("tablist", { name: "Record types" });
    expect(screen.queryByRole("button", { name: /Add New Line/ })).not.toBeInTheDocument();

    fireEvent.click(within(types).getByRole("tab", { name: "Vaccinations" }));
    expect(await screen.findByRole("link", { name: /View details/ })).toHaveAttribute(
      "href",
      "/veterinary/animals/a1?records=vaccinations",
    );
    expect(screen.queryByRole("button", { name: /Add New Line/ })).not.toBeInTheDocument();
  });

  it("still adds study records and weighings here", async () => {
    await renderPage();
    expect(await screen.findByRole("button", { name: /Add New Line/ })).toBeVisible();
    fireEvent.click(screen.getByRole("tab", { name: "Weight" }));
    expect(await screen.findByRole("button", { name: /Add New Line/ })).toBeVisible();
  });

  it("does not show Implant", async () => {
    await renderPage();
    expect(screen.queryByRole("tab", { name: "Implant" })).not.toBeInTheDocument();
  });

  it("opens on Study Records, as Odoo does", async () => {
    await renderPage();
    expect(screen.getByRole("tab", { name: "Study Records" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    // The heading the tab renders, not just the tab: asserting the tab exists
    // would pass whichever one was open.
    expect(await screen.findByText("Study history")).toBeVisible();
  });

  it("puts the chatter thread behind the Comments tab", async () => {
    await renderPage();
    expect(screen.queryByTestId("chatter")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Comments" }));
    expect(await screen.findByTestId("chatter")).toBeInTheDocument();
  });

  it("lists the animal's files on the Attachments tab, open", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("tab", { name: "Attachments" }));
    expect(await screen.findByText("Health cert.pdf")).toBeVisible();
    expect(screen.getByRole("button", { name: "Attach" })).toBeVisible();
  });
});

describe("the header", () => {
  it("has the live form's left column, in order", async () => {
    await renderPage();
    expect(columnLabels("header-left")).toEqual([
      "Species",
      "Strain",
      "Current Status",
      "ID Number",
      "Sex",
      "Date of Birth",
      "Date of Death",
      "Chip ID",
    ]);
  });

  it("has the live form's right column, in order", async () => {
    await renderPage();
    expect(columnLabels("header-right")).toEqual([
      "Born In House",
      "Maternal Chip ID",
      "Paternal Chip ID",
      // Shown again (user feedback, 2026-11-18).
      "Date of Arrival",
      "Supplier",
      "PO Number",
      "Number of Times Dosed",
      "Number of Times Bled",
    ]);
  });

  it("ends with notes, location and temperament across the page", async () => {
    await renderPage();
    expect(columnLabels("header-full")).toEqual([
      "Additional Notes",
      "Location",
      "Temperament",
    ]);
  });

  it.each([
    "Protein Dosed?",
    "Surgery Attempted?",
    "Body Weight Percentage Change",
    "Vendor",
  ])("does not show %s", async (label) => {
    // The fixture HOLDS a value for every one of these, so an absent label is
    // the page leaving it out, not a blank being skipped.
    await renderPage();
    const header = screen.getByLabelText("Animal details");
    expect(within(header).queryByText(label)).not.toBeInTheDocument();
  });

  it("shows the date of birth through the date formatter, with the age beside it", async () => {
    // No settings provider in a test, so the company default (MM/DD/YYYY)
    // applies. What matters is that the raw ISO value is not what's printed.
    await renderPage();
    const left = within(screen.getByTestId("header-left"));
    expect(left.getByText("03/06/2024")).toBeVisible();
    expect(left.queryByText("2024-03-06")).not.toBeInTheDocument();
    expect(left.getByText(/2 yrs 1 mths/)).toBeVisible();
  });

  it("shows the record fields the right column carries", async () => {
    await renderPage();
    const right = within(screen.getByTestId("header-right"));
    expect(right.getByText("F2393")).toBeVisible();
    expect(right.getByText("Yes")).toBeVisible();
    expect(right.getByText("3")).toBeVisible();
  });
});

describe("editing", () => {
  it("puts Save changes and Cancel at the top right, as Create is on the create page", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const save = await screen.findByRole("button", { name: "Save changes" });
    const cancel = screen.getByRole("button", { name: "Cancel" });
    // In the page header with the animal's name, not under the form.
    const header = screen.getByRole("heading", { level: 1 }).closest(".sticky")!;
    expect(header).toContainElement(save);
    expect(header).toContainElement(cancel);
    // The tabs still follow the form directly.
    expect(screen.getByRole("tablist", { name: "Record tabs" })).toBeVisible();
    fireEvent.click(cancel);
    expect(await screen.findByRole("button", { name: "Edit" })).toBeVisible();
  });
});

describe("figures Odoo kept on a tab", () => {
  it("shows the highest pain category beside Study Records", async () => {
    await renderPage();
    expect(await screen.findByText("Highest pain category: C")).toBeVisible();
  });

  it("shows the current weight beside Weight, not in the header", async () => {
    await renderPage();
    expect(screen.queryByText(/Current weight/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Weight" }));
    // In the species' unit: this fixture is a marmoset, weighed in grams.
    expect(await screen.findByText("Current weight: 469.3 g")).toBeVisible();
  });

  it("shows the last and next physical beside Physical", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("tab", { name: "Veterinary Care" }));
    fireEvent.click(await screen.findByRole("tab", { name: "Physical" }));
    const line = await screen.findByText(/Last physical:/);
    expect(line).toHaveTextContent("Last physical: 01/10/2026 · Next due: 01/10/2027");
  });
});
