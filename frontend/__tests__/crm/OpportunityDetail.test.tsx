/**
 * The opportunity page (CRM rebuild, layer C, stage C1).
 *
 * The outcomes a salesperson triggers from here: Mark Lost demands a reason;
 * "Create quotation" waits for a customer and then opens the quotation it
 * raised; Restore is a manager's button and nobody else's.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { OpportunityDetailContent } from "@/app/(dashboard)/crm/components/OpportunityDetailContent";
import * as crm from "@/lib/crm";
import * as sales from "@/lib/sales";
import type { CrmOpportunity } from "@/lib/crm";

jest.mock("@/lib/crm", () => ({
  ...jest.requireActual("@/lib/crm"),
  getOpportunity: jest.fn(),
  fetchStages: jest.fn(),
  markOpportunityLost: jest.fn(),
  markOpportunityWon: jest.fn(),
  moveOpportunity: jest.fn(),
  restoreOpportunity: jest.fn(),
  createQuotationFromOpportunity: jest.fn(),
  handOverOpportunity: jest.fn(),
}));

jest.mock("@/lib/sales", () => ({
  ...jest.requireActual("@/lib/sales"),
  fetchLostReasons: jest.fn(),
}));

const mockChatterProps = jest.fn();
jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: (props: { title?: string }) => {
    mockChatterProps(props);
    return <div data-testid="chatter" />;
  },
}));


const push = jest.fn();
jest.mock("next/navigation", () => ({
  useParams: () => ({ id: "opp-1" }),
  useRouter: () => ({ push }),
  usePathname: () => "/crm/opportunities/opp-1",
  useSearchParams: () => new URLSearchParams(),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ decimalAccuracy: 2, defaultCurrency: "USD" }),
}));

// Mutable per test: which groups the signed-in user holds.
let groups: { app_name: string; permissions: string[] }[] = [];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "sales@test.com",
        full_name: "Test Sales",
        is_admin: false,
        active: true,
        email_verified: true,
        is_locked: false,
        last_login: null,
        profile: null,
        groups,
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

const NEW = { id: "s-new", name: "New", kind: "open" as const, sequence: 0, fold: false };

function makeOpp(overrides: Partial<CrmOpportunity> = {}): CrmOpportunity {
  return {
    id: "opp-1",
    name: "Dog PK crossover",
    state: "open",
    stage: NEW,
    stage_entered_at: null,
    days_in_stage: 3,
    partner: { id: "p-1", name: "Acme Pharma" },
    contact_name: "Jo Bloggs",
    email: "jo@acme.test",
    phone: null,
    job_title: null,
    expected_revenue: "1000.00",
    probability: "10",
    weighted_revenue: "100.00",
    priority: 1,
    salesperson: { id: "user-1", full_name: "Test Sales", email: "sales@test.com" },
    team: { id: "t-1", name: "Sales" },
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

const getOpportunity = crm.getOpportunity as jest.Mock;
const fetchStages = crm.fetchStages as jest.Mock;
const markOpportunityLost = crm.markOpportunityLost as jest.Mock;
const createQuotationFromOpportunity = crm.createQuotationFromOpportunity as jest.Mock;
const restoreOpportunity = crm.restoreOpportunity as jest.Mock;
const fetchLostReasons = sales.fetchLostReasons as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  groups = [{ app_name: "crm", permissions: ["read", "create", "update"] }];
  fetchStages.mockResolvedValue([
    { ...NEW, probability: "10", requirements: null, on_quotation_sent: false, is_active: true, opportunity_count: 0 },
    { id: "s-won", name: "Won", kind: "won", sequence: 1, fold: true, probability: "100", requirements: null, on_quotation_sent: false, is_active: true, opportunity_count: 0 },
  ]);
  fetchLostReasons.mockResolvedValue([
    { id: "reason-1", name: "Too expensive", is_active: true, usage_count: 0 },
    { id: "reason-2", name: "Client Not Responding to Us", is_active: true, usage_count: 0 },
  ]);
});

describe("OpportunityDetailContent", () => {
  it("heads its thread with the Chatter's own title, Audit Trail, not History", async () => {
    getOpportunity.mockResolvedValue(makeOpp());
    render(<OpportunityDetailContent />);
    expect(await screen.findByTestId("chatter")).toBeInTheDocument();
    expect(mockChatterProps.mock.lastCall?.[0].title).toBeUndefined();
  });

  it("marks lost with a reason and a note on the thread", async () => {
    const lostOpp = makeOpp({ state: "lost", lost_at: "2026-10-13T10:00:00Z", lost_reason_name: "Client Not Responding to Us", probability: "0" });
    // Open at first; after the mutation the page refetches and the server says lost.
    getOpportunity.mockResolvedValueOnce(makeOpp()).mockResolvedValue(lostOpp);
    markOpportunityLost.mockResolvedValue(lostOpp);
    render(<OpportunityDetailContent />);
    expect(await screen.findByRole("heading", { level: 1, name: "Dog PK crossover" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /mark lost/i }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: /^mark lost$/i });
    expect(confirm).toBeDisabled();
    await within(dialog).findByRole("option", { name: "Client Not Responding to Us" });
    fireEvent.change(within(dialog).getByLabelText(/reason/i), { target: { value: "reason-2" } });
    fireEvent.change(within(dialog).getByLabelText(/note/i), { target: { value: "Went quiet." } });
    fireEvent.click(confirm);

    await waitFor(() =>
      expect(markOpportunityLost).toHaveBeenCalledWith("opp-1", { lost_reason_id: "reason-2", note: "Went quiet." }),
    );
    expect(await screen.findByTestId("lost-summary")).toHaveTextContent("Client Not Responding to Us");
    // Closed: the outcome buttons are gone, and this user cannot restore.
    expect(screen.queryByRole("button", { name: /mark lost/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /restore/i })).not.toBeInTheDocument();
  });

  it("shows Restore to a manager only", async () => {
    groups = [{ app_name: "crm", permissions: ["read", "create", "update", "read_all", "restore"] }];
    getOpportunity
      .mockResolvedValueOnce(makeOpp({ state: "lost", lost_at: "2026-10-13T10:00:00Z", lost_reason_name: "Too expensive", lost_from_stage: NEW }))
      .mockResolvedValue(makeOpp());
    restoreOpportunity.mockResolvedValue(makeOpp());
    render(<OpportunityDetailContent />);
    await screen.findByTestId("lost-summary");

    const restore = screen.getByRole("button", { name: /restore to new/i });
    fireEvent.click(restore);
    await waitFor(() => expect(restoreOpportunity).toHaveBeenCalledWith("opp-1"));
    expect(await screen.findByRole("button", { name: /mark lost/i })).toBeInTheDocument();
  });

  it("offers Create quotation only with Sales rights, and only once a customer is set", async () => {
    getOpportunity.mockResolvedValue(makeOpp({ partner: null }));
    render(<OpportunityDetailContent />);
    await screen.findByRole("heading", { level: 1, name: "Dog PK crossover" });
    // No Sales create → the button is not offered at all.
    expect(screen.queryByRole("button", { name: /create quotation/i })).not.toBeInTheDocument();
    expect(screen.getByText(/set the customer, then raise the quotation/i)).toBeInTheDocument();
  });

  it("raises the quotation from the opportunity and opens it", async () => {
    groups = [
      { app_name: "crm", permissions: ["read", "create", "update"] },
      { app_name: "sales", permissions: ["read", "create", "update"] },
    ];
    getOpportunity.mockResolvedValue(makeOpp());
    createQuotationFromOpportunity.mockResolvedValue({ id: "so-9", name: "SO00009" });
    render(<OpportunityDetailContent />);
    await screen.findByRole("heading", { level: 1, name: "Dog PK crossover" });

    // The header button and the Quotations section both offer it; either opens the same dialog.
    fireEvent.click(screen.getAllByRole("button", { name: /create quotation/i })[0]);
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/quotation date/i), { target: { value: "2026-10-13" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /^create quotation$/i }));

    await waitFor(() =>
      expect(createQuotationFromOpportunity).toHaveBeenCalledWith("opp-1", {
        date_order: "2026-10-13",
        validity_date: null,
        note: null,
      }),
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/sales/so-9"));
  });
});
