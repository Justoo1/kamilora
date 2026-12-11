/**
 * The pipeline board (CRM rebuild, layer C, stage C1), against a mocked data
 * layer.
 *
 * What a salesperson relies on: a column per stage with the right cards in it,
 * folded Won/Lost strips that hide closed deals, a Mine/All switch that exists
 * only for someone who may see everything (and really narrows the request),
 * and bulk Mark Lost that demands a reason.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { PipelineBoard } from "@/app/(dashboard)/crm/components/PipelineBoard";
import * as crm from "@/lib/crm";
import * as sales from "@/lib/sales";
import type { CrmOpportunity, CrmPipeline, CrmStage } from "@/lib/crm";

jest.mock("@/lib/crm", () => ({
  ...jest.requireActual("@/lib/crm"),
  fetchPipeline: jest.fn(),
  fetchOpportunities: jest.fn(),
  fetchStages: jest.fn(),
  moveOpportunity: jest.fn(),
  markOpportunityLost: jest.fn(),
  bulkMarkOpportunitiesLost: jest.fn(),
  bulkDeleteOpportunities: jest.fn(),
}));

jest.mock("@/lib/sales", () => ({
  ...jest.requireActual("@/lib/sales"),
  fetchLostReasons: jest.fn(),
}));

// Mutable per test: the address's query string, and where a view switch goes.
let mockParams = new URLSearchParams();
const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: mockReplace }),
  usePathname: () => "/crm/opportunities",
  useSearchParams: () => mockParams,
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ decimalAccuracy: 2, defaultCurrency: "USD" }),
}));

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
        groups: [{ app_name: "crm", permissions: ["read", "create", "update"] }],
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

function stage(overrides: Partial<CrmStage> & { id: string; name: string }): CrmStage {
  return {
    sequence: 0,
    kind: "open",
    probability: "10",
    fold: false,
    requirements: null,
    on_quotation_sent: false,
    is_active: true,
    opportunity_count: 0,
    ...overrides,
  };
}

function opp(overrides: Partial<CrmOpportunity> & { id: string; name: string; stage: CrmStage }): CrmOpportunity {
  const { stage: s, ...rest } = overrides;
  return {
    state: "open",
    stage_entered_at: null,
    days_in_stage: 0,
    partner: { id: "p-1", name: "Acme Pharma" },
    contact_name: null,
    email: null,
    phone: null,
    job_title: null,
    expected_revenue: "1000.00",
    probability: s.probability,
    weighted_revenue: "100.00",
    priority: 0,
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
    created_at: null,
    updated_at: null,
    ...rest,
    stage: { id: s.id, name: s.name, kind: s.kind, sequence: s.sequence, fold: s.fold },
  };
}

const NEW = stage({ id: "s-new", name: "New", sequence: 0 });
const QUALIFIED = stage({ id: "s-qual", name: "Qualified", sequence: 1, probability: "30" });
const WON = stage({ id: "s-won", name: "Won", sequence: 2, kind: "won", probability: "100", fold: true });
const LOST = stage({ id: "s-lost", name: "Lost", sequence: 3, kind: "lost", probability: "0", fold: true });

function board(readAll: boolean): CrmPipeline {
  const a = opp({ id: "o-1", name: "Dog PK crossover", stage: NEW });
  const b = opp({ id: "o-2", name: "90-day tox in mice", stage: QUALIFIED, expected_revenue: "5000.00" });
  const w = opp({ id: "o-3", name: "Cerevel 1", stage: WON, state: "won", probability: "100" });
  return {
    columns: [
      { stage: NEW, opportunities: [a], count: 1, expected_revenue: "1000.00" },
      { stage: QUALIFIED, opportunities: [b], count: 1, expected_revenue: "5000.00" },
      { stage: WON, opportunities: [w], count: 1, expected_revenue: "1000.00" },
      { stage: LOST, opportunities: [], count: 0, expected_revenue: "0" },
    ],
    open_count: 2,
    open_expected_revenue: "6000.00",
    read_all: readAll,
  };
}

const fetchPipeline = crm.fetchPipeline as jest.Mock;
const fetchOpportunities = crm.fetchOpportunities as jest.Mock;
const fetchStages = crm.fetchStages as jest.Mock;
const markOpportunityLost = crm.markOpportunityLost as jest.Mock;
const fetchLostReasons = sales.fetchLostReasons as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  window.localStorage.clear();
  mockParams = new URLSearchParams();
  fetchStages.mockResolvedValue([NEW, QUALIFIED, WON, LOST]);
  fetchLostReasons.mockResolvedValue([
    { id: "reason-1", name: "Too expensive", is_active: true, usage_count: 0 },
    { id: "reason-2", name: "Client Not Responding to Us", is_active: true, usage_count: 0 },
  ]);
});

describe("PipelineBoard", () => {
  it("shows a column per stage with its cards, and folds Won and Lost to a count", async () => {
    fetchPipeline.mockResolvedValue(board(false));
    render(<PipelineBoard />);

    expect(await screen.findByText("Dog PK crossover")).toBeInTheDocument();
    expect(within(screen.getByTestId("column-s-new")).getByText("Dog PK crossover")).toBeInTheDocument();
    expect(within(screen.getByTestId("column-s-qual")).getByText("90-day tox in mice")).toBeInTheDocument();
    // The won deal sits in a folded strip: its name is not rendered, its count is.
    const won = screen.getByTestId("column-s-won");
    expect(within(won).queryByText("Cerevel 1")).not.toBeInTheDocument();
    expect(within(won).getByText("1")).toBeInTheDocument();
    // The excluded case: the qualified card is not in the New column.
    expect(within(screen.getByTestId("column-s-new")).queryByText("90-day tox in mice")).not.toBeInTheDocument();

    // Unfold and the card appears.
    fireEvent.click(within(won).getByTitle("Expand Won"));
    expect(await within(screen.getByTestId("column-s-won")).findByText("Cerevel 1")).toBeInTheDocument();
  });

  it("offers no Mine/All switch to a salesperson, and never sends `mine` for them", async () => {
    fetchPipeline.mockResolvedValue(board(false));
    render(<PipelineBoard />);
    await screen.findByText("Dog PK crossover");

    expect(screen.queryByRole("group", { name: "Scope" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Pipeline");
    for (const call of fetchPipeline.mock.calls) {
      expect(call[0]).not.toHaveProperty("mine");
    }
  });

  it("opens on Mine for a manager and sends `mine` only while Mine is selected", async () => {
    fetchPipeline.mockResolvedValue(board(true));
    render(<PipelineBoard />);
    await screen.findByText("Dog PK crossover");

    const group = await screen.findByRole("group", { name: "Scope" });
    await waitFor(() => expect(within(group).getByRole("button", { name: "Mine" })).toHaveAttribute("aria-pressed", "true"));
    await waitFor(() => expect(fetchPipeline.mock.calls.at(-1)[0]).toMatchObject({ mine: true }));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("My Pipeline");

    fireEvent.click(within(group).getByRole("button", { name: "All" }));
    await waitFor(() => expect(fetchPipeline.mock.calls.at(-1)[0]).not.toHaveProperty("mine"));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Pipeline");
  });

  it("bulk Mark lost needs a reason and sends exactly the selected card", async () => {
    fetchPipeline.mockResolvedValue(board(false));
    markOpportunityLost.mockResolvedValue(opp({ id: "o-1", name: "Dog PK crossover", stage: LOST, state: "lost" }));
    render(<PipelineBoard />);
    await screen.findByText("Dog PK crossover");

    fireEvent.click(screen.getByLabelText("Select Dog PK crossover"));
    fireEvent.click(await screen.findByRole("button", { name: /mark lost \(1\)/i }));

    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: /^mark lost$/i });
    expect(confirm).toBeDisabled();
    await within(dialog).findByRole("option", { name: "Client Not Responding to Us" });
    fireEvent.change(within(dialog).getByLabelText(/reason/i), { target: { value: "reason-2" } });
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);

    await waitFor(() =>
      expect(markOpportunityLost).toHaveBeenCalledWith("o-1", { lost_reason_id: "reason-2", note: null }),
    );
  });

  it("searching sends the term and nothing else changes", async () => {
    fetchPipeline.mockResolvedValue(board(false));
    render(<PipelineBoard />);
    await screen.findByText("Dog PK crossover");

    fireEvent.change(screen.getByLabelText("Search opportunities"), { target: { value: "mice" } });
    await waitFor(() => expect(fetchPipeline.mock.calls.at(-1)[0]).toEqual({ search: "mice" }));
  });

  it("shows the List view on the same page, with every cell under its heading", async () => {
    fetchPipeline.mockResolvedValue(board(false));
    fetchOpportunities.mockResolvedValue({
      items: [
        opp({ id: "o-1", name: "Dog PK crossover", stage: NEW }),
        opp({ id: "o-2", name: "90-day tox in mice", stage: QUALIFIED, expected_revenue: "5000.00" }),
      ],
      total: 2,
      page: 1,
      size: 25,
      pages: 1,
    });
    mockParams = new URLSearchParams("view=list");
    render(<PipelineBoard />);

    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Pipeline");
    expect(screen.getByRole("button", { name: "List" })).toHaveAttribute("aria-pressed", "true");
    const table = await screen.findByRole("table");
    expect(screen.queryByTestId("column-s-new")).not.toBeInTheDocument();

    // One header row with a heading per column, and a cell per heading on each
    // body row — the old page nested a <tr> inside the kit's own and the
    // columns drifted (Q6).
    const [head, ...body] = within(table).getAllByRole("row");
    const headings = within(head).getAllByRole("columnheader").map((h) => h.textContent);
    expect(headings).toEqual(["", "Opportunity", "Customer", "Stage", "Expected", "Prob.", "Salesperson", "Closing", "Priority"]);
    expect(body).toHaveLength(2);
    for (const row of body) expect(within(row).getAllByRole("cell")).toHaveLength(headings.length);

    // The page's search box feeds the list as well as the board.
    fireEvent.change(screen.getByLabelText("Search opportunities"), { target: { value: "tox" } });
    await waitFor(() => expect(fetchOpportunities.mock.calls.at(-1)[0]).toMatchObject({ search: "tox", page: 1 }));

    fireEvent.click(screen.getByRole("button", { name: "Board" }));
    expect(mockReplace).toHaveBeenCalledWith("/crm/opportunities?view=board");
    expect(window.localStorage.getItem("crm-pipeline-view")).toBe("board");
  });

  it("opens on the last view used when the address names none", async () => {
    window.localStorage.setItem("crm-pipeline-view", "list");
    fetchPipeline.mockResolvedValue(board(false));
    fetchOpportunities.mockResolvedValue({ items: [], total: 0, page: 1, size: 25, pages: 0 });
    render(<PipelineBoard />);

    expect(await screen.findByText("No opportunities here.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "List" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByTestId("column-s-new")).not.toBeInTheDocument();
  });
});
