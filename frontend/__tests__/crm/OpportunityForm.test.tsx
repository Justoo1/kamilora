/**
 * The opportunity form (CRM rebuild, QA round 1 — Q1 to Q3; round 3 — Q13 to Q15).
 *
 * What a salesperson leans on: a company customer offers its own people as
 * the contact pick and a pick fills the contact details; an individual
 * customer is the contact; the salesperson starts as the signed-in person by
 * name; the team starts blank. Creating asks for neither a stage nor a
 * probability (the first open stage sets both); Probability % is on the edit
 * form as the override. The duplicate warning stops checking once the save
 * is under way, so the record just created is never flagged as its own
 * duplicate on the way to its page.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { OpportunityForm } from "@/app/(dashboard)/crm/components/OpportunityForm";
import * as crm from "@/lib/crm";
import * as partners from "@/lib/partners";
import * as directory from "@/lib/user-directory";
import type { PartnerResponse } from "@/lib/partners";
import type { CrmOpportunity } from "@/lib/crm";

jest.mock("@/lib/crm", () => ({
  ...jest.requireActual("@/lib/crm"),
  fetchTeams: jest.fn(),
  fetchDuplicates: jest.fn(),
  createOpportunity: jest.fn(),
}));
jest.mock("@/lib/sales", () => ({
  ...jest.requireActual("@/lib/sales"),
  fetchSaleTags: jest.fn().mockResolvedValue([]),
}));
jest.mock("@/lib/partners", () => ({
  ...jest.requireActual("@/lib/partners"),
  getPartner: jest.fn(),
}));
jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: jest.fn(),
}));

// The customer picker is its own component with its own tests; here it is two
// buttons standing in for "a company was picked" and "an individual was picked".
jest.mock("@/components/shared/PartnerCombobox", () => ({
  PartnerCombobox: ({
    value,
    onChange,
    inputId,
    anyPartner,
  }: {
    value: { id: string; name: string } | null;
    onChange: (p: { id: string; name: string } | null) => void;
    inputId?: string;
    anyPartner?: boolean;
  }) => (
    <div data-testid="customer-picker" data-any-partner={anyPartner ? "yes" : "no"}>
      <input id={inputId} readOnly value={value?.name ?? ""} />
      <button type="button" onClick={() => onChange({ id: "p-co", name: "Northwind Biologics" })}>
        pick company
      </button>
      <button type="button" onClick={() => onChange({ id: "p-ind", name: "Priya Shah" })}>
        pick individual
      </button>
    </div>
  ),
}));

const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ decimalAccuracy: 2, defaultCurrency: "USD" }),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "user-1", email: "sales@test.com", full_name: "Test Sales", groups: [] },
      accessToken: "token",
    },
  }),
}));

function partner(overrides: Partial<PartnerResponse>): PartnerResponse {
  return {
    id: "p-x",
    partner_type: "individual",
    name: "Someone",
    ref: null,
    is_customer: true,
    is_vendor: false,
    parent_id: null,
    job_position: null,
    email: null,
    phone: null,
    mobile: null,
    website: null,
    address_line1: null,
    address_line2: null,
    city: null,
    state: null,
    postal_code: null,
    country: null,
    currency: "USD",
    tax_id: null,
    payment_terms: null,
    user_id: null,
    notes: null,
    pricelist_id: null,
    resolved_pricelist_id: null,
    resolved_pricelist_name: null,
    is_active: true,
    created_at: "2026-10-01T00:00:00Z",
    updated_at: "2026-10-01T00:00:00Z",
    parent: null,
    children: [],
    tags: [],
    user: null,
    ...overrides,
  };
}

/** An open opportunity in New, for the edit form. */
function makeOpp(overrides: Partial<CrmOpportunity> = {}): CrmOpportunity {
  return {
    id: "opp-1",
    name: "Dog PK crossover",
    state: "open",
    stage: { id: "s-new", name: "New", kind: "open", sequence: 0, fold: false },
    stage_entered_at: null,
    days_in_stage: 3,
    partner: { id: "p-co", name: "Northwind Biologics" },
    contact_name: "Priya Shah",
    email: "priya@northwind.example",
    phone: null,
    job_title: null,
    expected_revenue: "1000.00",
    // Not the stage's 10, so a form that showed the stage's figure instead of
    // the opportunity's would not pass by luck.
    probability: "35",
    weighted_revenue: "350.00",
    priority: 1,
    salesperson: { id: "user-1", full_name: "Test Sales", email: "sales@test.com" },
    team: null,
    expected_close_on: null,
    won_at: null,
    lost_at: null,
    lost_reason_id: null,
    lost_reason_name: null,
    lost_from_stage: null,
    description: null,
    referred_by: null,
    source: null,
    tags: [],
    quotations: [],
    study: null,
    created_at: "2026-10-10T00:00:00Z",
    updated_at: null,
    ...overrides,
  };
}

const RECORDS: Record<string, PartnerResponse> = {
  "p-co": partner({
    id: "p-co",
    partner_type: "company",
    name: "Northwind Biologics",
    children: [
      { id: "c-priya", name: "Priya Shah", partner_type: "individual" },
      { id: "c-lab", name: "Northwind Lab Services", partner_type: "company" },
      { id: "c-tom", name: "Tom Okafor", partner_type: "individual" },
    ],
  }),
  "c-priya": partner({
    id: "c-priya",
    name: "Priya Shah",
    parent_id: "p-co",
    email: "priya@northwind.example",
    phone: "+44 20 7946 0001",
    job_position: "Head of Toxicology",
  }),
  "p-ind": partner({
    id: "p-ind",
    name: "Priya Shah",
    email: "priya@example.com",
    phone: "+1 555 0100",
    job_position: "Consultant",
  }),
};

const fetchTeams = crm.fetchTeams as jest.Mock;
const fetchDuplicates = crm.fetchDuplicates as jest.Mock;
const createOpportunity = crm.createOpportunity as jest.Mock;
const getPartner = partners.getPartner as jest.Mock;
const listUserDirectory = directory.listUserDirectory as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  fetchTeams.mockResolvedValue([{ id: "t-sales", name: "Sales" }]);
  fetchDuplicates.mockResolvedValue([]);
  getPartner.mockImplementation((id: string) => Promise.resolve(RECORDS[id]));
  // The signed-in user is deliberately not first, so a picker that fell back
  // to the first entry would not pass the default assertion by luck.
  listUserDirectory.mockResolvedValue([
    { id: "u-2", email: "morgan@test.com", full_name: "Morgan Manager", active: true },
    { id: "user-1", email: "sales@test.com", full_name: "Test Sales", active: true },
  ]);
});

describe("OpportunityForm", () => {
  it("starts with the signed-in salesperson by name and no team, and sends them so", async () => {
    createOpportunity.mockResolvedValue({ id: "opp-9" });
    render(<OpportunityForm mode="create" />);

    // The pickers are searchable dropdowns: the trigger shows the choice, the
    // list opens on click.
    const salesperson = screen.getByLabelText("Salesperson");
    expect(salesperson).toHaveTextContent("Test Sales");
    fireEvent.click(salesperson);
    expect(await screen.findByText("Morgan Manager")).toBeInTheDocument();
    expect(screen.queryByText("Me")).not.toBeInTheDocument();
    fireEvent.keyDown(screen.getByPlaceholderText("Search people…"), { key: "Escape" });

    const team = screen.getByLabelText("Sales team");
    expect(team).toHaveTextContent("No team");
    fireEvent.click(team);
    expect(await screen.findByText("Sales")).toBeInTheDocument();
    expect(screen.queryByText("My team")).not.toBeInTheDocument();
    fireEvent.keyDown(screen.getByPlaceholderText("Search teams…"), { key: "Escape" });

    fireEvent.change(screen.getByLabelText(/Opportunity/), { target: { value: "Dog PK crossover" } });
    fireEvent.click(screen.getByRole("button", { name: "Create opportunity" }));
    await waitFor(() =>
      expect(createOpportunity).toHaveBeenCalledWith(
        expect.objectContaining({ name: "Dog PK crossover", salesperson_id: "user-1", team_id: null }),
      ),
    );
  });

  it("lets the customer be any partner, not only one marked Customer", () => {
    /* Nii, 2026-10-23: partners set up as vendors could not be found here.
       Odoo's crm.lead.partner_id has no role filter. */
    render(<OpportunityForm mode="create" />);
    expect(screen.getByTestId("customer-picker")).toHaveAttribute("data-any-partner", "yes");
  });

  it("offers a company customer's individuals as the contact and fills the details on a pick", async () => {
    render(<OpportunityForm mode="create" />);
    fireEvent.click(screen.getByRole("button", { name: "pick company" }));

    const contact = screen.getByLabelText("Contact name");
    await waitFor(() => expect(contact).toHaveAttribute("role", "combobox"));
    fireEvent.focus(contact);
    const list = await screen.findByRole("listbox", { name: "Contacts" });
    expect(within(list).getByRole("option", { name: "Priya Shah" })).toBeInTheDocument();
    expect(within(list).getByRole("option", { name: "Tom Okafor" })).toBeInTheDocument();
    // A child company is not a person to call.
    expect(within(list).queryByRole("option", { name: "Northwind Lab Services" })).not.toBeInTheDocument();

    fireEvent.change(contact, { target: { value: "pri" } });
    expect(within(list).queryByRole("option", { name: "Tom Okafor" })).not.toBeInTheDocument();
    fireEvent.mouseDown(within(list).getByRole("option", { name: "Priya Shah" }));

    expect(contact).toHaveValue("Priya Shah");
    await waitFor(() => expect(screen.getByLabelText("Email")).toHaveValue("priya@northwind.example"));
    expect(screen.getByLabelText("Phone")).toHaveValue("+44 20 7946 0001");
    expect(screen.getByLabelText("Job title")).toHaveValue("Head of Toxicology");
    expect(screen.queryByRole("listbox", { name: "Contacts" })).not.toBeInTheDocument();
  });

  it("takes an individual customer as the contact", async () => {
    render(<OpportunityForm mode="create" />);
    // Something typed before the pick survives when the record has no value for it.
    fireEvent.change(screen.getByLabelText("Job title"), { target: { value: "Buyer" } });
    getPartner.mockImplementation((id: string) =>
      Promise.resolve(id === "p-ind" ? { ...RECORDS["p-ind"], job_position: null } : RECORDS[id]),
    );
    fireEvent.click(screen.getByRole("button", { name: "pick individual" }));

    await waitFor(() => expect(screen.getByLabelText("Contact name")).toHaveValue("Priya Shah"));
    expect(screen.getByLabelText("Email")).toHaveValue("priya@example.com");
    expect(screen.getByLabelText("Phone")).toHaveValue("+1 555 0100");
    expect(screen.getByLabelText("Job title")).toHaveValue("Buyer");
    expect(screen.getByLabelText("Contact name")).not.toHaveAttribute("role", "combobox");
  });

  it("asks for neither a probability nor a stage on create, and sends neither", async () => {
    createOpportunity.mockResolvedValue({ id: "opp-9" });
    render(<OpportunityForm mode="create" />);

    expect(screen.getByLabelText(/Expected revenue/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Probability %")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Stage")).not.toBeInTheDocument();
    expect(screen.queryByText("First stage")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Opportunity/), { target: { value: "Dog PK crossover" } });
    fireEvent.click(screen.getByRole("button", { name: "Create opportunity" }));
    await waitFor(() => expect(createOpportunity).toHaveBeenCalledTimes(1));
    const payload = createOpportunity.mock.calls[0][0];
    expect(payload).not.toHaveProperty("probability");
    expect(payload).not.toHaveProperty("stage_id");
  });

  it("keeps Probability % on edit, holding the opportunity's own figure", async () => {
    render(<OpportunityForm mode="edit" opportunity={makeOpp()} onSaved={jest.fn()} onCancel={jest.fn()} />);

    expect(screen.getByLabelText("Probability %")).toHaveValue(35);
    expect(screen.queryByLabelText("Stage")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeInTheDocument();
  });

  it("stops the duplicate check once the save is under way, so the new record is not flagged as its own duplicate", async () => {
    // The first answer is "nothing like it"; any check after the save would
    // find the record just created.
    fetchDuplicates.mockResolvedValueOnce([]).mockResolvedValue([
      { id: "opp-9", name: "Dog PK crossover", partner_name: "Northwind Biologics", stage_name: "New", salesperson_name: null, match: "partner_and_name" },
    ]);
    // The save takes a beat, as a real request does.
    createOpportunity.mockImplementation(() => new Promise((resolve) => setTimeout(() => resolve({ id: "opp-9" }), 30)));
    render(<OpportunityForm mode="create" />);

    fireEvent.click(screen.getByRole("button", { name: "pick company" }));
    fireEvent.change(screen.getByLabelText(/Opportunity/), { target: { value: "Dog PK crossover" } });
    await waitFor(() => expect(fetchDuplicates).toHaveBeenCalledTimes(1));
    expect(fetchDuplicates).toHaveBeenCalledWith(expect.objectContaining({ partner_id: "p-co", name: "Dog PK crossover" }));

    fireEvent.click(screen.getByRole("button", { name: "Create opportunity" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/crm/opportunities/opp-9"));
    expect(fetchDuplicates).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(/already exists?./)).not.toBeInTheDocument();
  });
});
