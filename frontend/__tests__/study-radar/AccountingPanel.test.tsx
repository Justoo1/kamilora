/**
 * The Accounting tab, against a mocked data layer.
 *
 * What is worth pinning: the variance is named rather than shown as a signed
 * number, and the panel is absent entirely — not merely blanked — for a
 * caller the server withheld the financials from. Change orders have moved to
 * their own tab/panel — see `ChangeOrdersPanel.test.tsx`.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AccountingPanel } from "@/components/study-radar/AccountingPanel";
import * as api from "@/lib/study-radar";
import type { InvoiceScheduleContainer } from "@/lib/study-radar";
import { makeFullStudy } from "@/test-fixtures/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchStudyRevenue: jest.fn(),
  fetchInvoiceSchedule: jest.fn(),
  fetchStatuses: jest.fn(),
  generateInvoiceSchedule: jest.fn(),
  resyncBaseValue: jest.fn(),
  fetchAdvances: jest.fn(),
  deleteInvoiceScheduleContainer: jest.fn(),
  fetchStudyInvoices: jest.fn(),
}));

let groups: { app_name: string; permissions: string[] }[] = [];

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "costing@test.com",
        full_name: "Test Costing",
        is_admin: false,
        active: true,
        email_verified: true,
        is_locked: false,
        last_login: null,
        profile: null,
        get groups() {
          return groups;
        },
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

function withVerbs(...permissions: string[]) {
  groups = [
    { app_name: "study_radar", permissions: ["read", "view_financials", ...permissions] },
  ];
}

const STATUS_ID = "status-1";

function makeContainer(
  overrides: Partial<InvoiceScheduleContainer> = {},
): InvoiceScheduleContainer {
  return {
    id: "isc-1",
    study_id: "11111111-1111-1111-1111-111111111111",
    template_id: "tpl-1",
    change_order_id: null,
    name: "On Award",
    percentage: "20.00",
    amount_to_invoice: "25000.00",
    status_to_invoice_at_id: STATUS_ID,
    needs_invoicing: false,
    invoice_id: null,
    estimated_date: null,
    start_date: null,
    completion_date: null,
    sequence: 10,
    notes: null,
    version: 1,
    ...overrides,
  };
}

const study = makeFullStudy();

const fetchStudyRevenue = api.fetchStudyRevenue as jest.Mock;
const fetchInvoiceSchedule = api.fetchInvoiceSchedule as jest.Mock;

function revenue(overrides: Partial<api.StudyRevenue> = {}): api.StudyRevenue {
  return {
    study_id: study.id,
    as_of: "2026-06-15",
    currency: "USD",
    study_value: "125000.00",
    percent_complete: "10.00",
    revenue_recognized: "12500.00",
    revenue_invoiced: "0.00",
    revenue_variance: "12500.00",
    wip: "12500.00",
    deferred: "0.00",
    unapplied_advance_balance: "0.00",
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  withVerbs("manage_costing", "manage_invoice_schedule");
  fetchStudyRevenue.mockResolvedValue(revenue());
  fetchInvoiceSchedule.mockResolvedValue([]);
  (api.fetchStatuses as jest.Mock).mockResolvedValue([
    { id: STATUS_ID, code: "won", name: "Won" },
  ]);
  (api.fetchAdvances as jest.Mock).mockResolvedValue([]);
  (api.fetchStudyInvoices as jest.Mock).mockResolvedValue([]);
});

function makeInvoice(
  overrides: Partial<api.StudyInvoiceItem> = {},
): api.StudyInvoiceItem {
  return {
    id: "inv-1",
    number: "INV/2026/00001",
    invoice_type: "out_invoice",
    partner_id: "partner-1",
    date: "2026-06-01",
    status: "posted",
    currency: "USD",
    amount_total: "25000.00",
    amount_residual: "25000.00",
    ref: null,
    ...overrides,
  };
}

describe("AccountingPanel", () => {
  it("withholds the whole panel when the server withheld the financials", () => {
    // The block is never sent to a caller without `view_financials`. The legacy
    // Accounting tab was merely invisible while the data still reached the
    // browser.
    render(<AccountingPanel study={makeFullStudy({ financials: null })} />);
    expect(screen.getByText(/financial details are restricted/i)).toBeInTheDocument();
    expect(screen.queryByText(/study value/i)).not.toBeInTheDocument();
  });

  it("shows both WIP and Deferred, not just whichever variance is positive", async () => {
    render(<AccountingPanel study={study} />);
    expect(await screen.findByText("WIP")).toBeInTheDocument();
    expect(screen.getByText(/earned, not yet billed/i)).toBeInTheDocument();
    expect(screen.getByText("Deferred")).toBeInTheDocument();
    expect(screen.getByText(/billed, not yet earned/i)).toBeInTheDocument();
  });

  it("reads a zeroed-out side as $0.00, not hidden", async () => {
    fetchStudyRevenue.mockResolvedValue(
      revenue({
        revenue_recognized: "0.00",
        revenue_invoiced: "25000.00",
        revenue_variance: "-25000.00",
        wip: "0.00",
        deferred: "25000.00",
      }),
    );
    render(<AccountingPanel study={study} />);
    expect(await screen.findByText("Deferred")).toBeInTheDocument();
    expect(screen.getByText("WIP")).toBeInTheDocument();
    const wipFigure = screen.getByText("WIP").closest("div") as HTMLElement;
    expect(wipFigure).toHaveTextContent("$0.00");
  });

  it("says the revenue figures are not cached", async () => {
    // Worth stating on the screen: the number moving between two visits is the
    // intended behaviour, not a bug somebody should report.
    render(<AccountingPanel study={study} />);
    expect(
      await screen.findByText(/recomputed on every read/i),
    ).toBeInTheDocument();
  });

  // ── Billing schedule ───────────────────────────────────────────────────────

  it("distinguishes a billed container from one that is merely ready", async () => {
    fetchInvoiceSchedule.mockResolvedValue([
      makeContainer({ id: "a", name: "On Award", invoice_id: "inv-1" }),
      makeContainer({ id: "b", name: "Study Set-Up", needs_invoicing: true }),
      makeContainer({ id: "c", name: "Protocol Issued" }),
    ]);
    render(<AccountingPanel study={study} />);

    // Scoped to each row: "Invoiced" is also the label of a revenue figure
    // higher up the panel, and an unscoped query matches both.
    const awardRow = (await screen.findByText("On Award")).closest("tr")!;
    expect(within(awardRow).getByText("Invoiced")).toBeInTheDocument();

    const setUpRow = screen.getByText("Study Set-Up").closest("tr")!;
    expect(within(setUpRow).getByText("Ready to invoice")).toBeInTheDocument();

    const protocolRow = screen.getByText("Protocol Issued").closest("tr")!;
    expect(within(protocolRow).getByText("Waiting")).toBeInTheDocument();
  });

  it("says stages are topped up, not rebuilt, once they exist", async () => {
    fetchInvoiceSchedule.mockResolvedValue([makeContainer()]);
    render(<AccountingPanel study={study} />);
    expect(
      await screen.findByRole("button", { name: /top up stages/i }),
    ).toBeInTheDocument();
  });

  // ── Permissions ────────────────────────────────────────────────────────────

  it("lets a reader see the money without changing any of it", async () => {
    withVerbs();
    fetchInvoiceSchedule.mockResolvedValue([makeContainer()]);
    render(<AccountingPanel study={study} />);

    expect(await screen.findByText("Recognised")).toBeInTheDocument();
    for (const name of [/top up stages/i, /resync from quotation/i]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("offers the resync only on a study that has a quotation to read", async () => {
    withVerbs("manage_costing");
    render(<AccountingPanel study={makeFullStudy({ sale_order_id: null })} />);
    await screen.findByText("Recognised");
    expect(
      screen.queryByRole("button", { name: /resync from quotation/i }),
    ).not.toBeInTheDocument();

    const { findByRole } = render(
      <AccountingPanel study={makeFullStudy({ sale_order_id: "so-1" })} />,
    );
    expect(
      await findByRole("button", { name: /resync from quotation/i }),
    ).toBeInTheDocument();
  });

  // ── Removing a stage ───────────────────────────────────────────────────────

  it("hides the remove control until Edit is on", async () => {
    fetchInvoiceSchedule.mockResolvedValue([makeContainer()]);
    render(<AccountingPanel study={study} />);
    await screen.findByText("On Award");

    expect(
      screen.queryByRole("button", { name: /remove on award/i }),
    ).not.toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: /^edit$/i }));
    expect(
      await screen.findByRole("button", { name: /remove on award/i }),
    ).toBeInTheDocument();
  });

  it("toggles back to Done and hides the remove controls again", async () => {
    fetchInvoiceSchedule.mockResolvedValue([makeContainer()]);
    render(<AccountingPanel study={study} />);
    await screen.findByText("On Award");

    fireEvent.click(await screen.findByRole("button", { name: /^edit$/i }));
    await screen.findByRole("button", { name: /remove on award/i });

    fireEvent.click(screen.getByRole("button", { name: /^done$/i }));
    expect(
      screen.queryByRole("button", { name: /remove on award/i }),
    ).not.toBeInTheDocument();
  });

  it("disables removing a stage that has already been invoiced", async () => {
    fetchInvoiceSchedule.mockResolvedValue([
      makeContainer({ invoice_id: "inv-1" }),
    ]);
    render(<AccountingPanel study={study} />);
    await screen.findByText("On Award");
    fireEvent.click(await screen.findByRole("button", { name: /^edit$/i }));

    expect(
      await screen.findByRole("button", { name: /remove on award/i }),
    ).toBeDisabled();
  });

  it("removes a stage after a reason is given", async () => {
    const deleteInvoiceScheduleContainer =
      api.deleteInvoiceScheduleContainer as jest.Mock;
    deleteInvoiceScheduleContainer.mockResolvedValue(undefined);
    fetchInvoiceSchedule.mockResolvedValue([makeContainer()]);
    render(<AccountingPanel study={study} />);
    await screen.findByText("On Award");

    fireEvent.click(await screen.findByRole("button", { name: /^edit$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /remove on award/i }));

    await screen.findByText(/remove “on award”/i);
    fireEvent.change(screen.getByLabelText(/reason/i), {
      target: { value: "Stage no longer applies." },
    });
    fireEvent.click(screen.getByRole("button", { name: /^remove$/i }));

    await waitFor(() =>
      expect(deleteInvoiceScheduleContainer).toHaveBeenCalledWith(
        "isc-1",
        "Stage no longer applies.",
      ),
    );
  });

  it("does not show the Edit button before any stages exist", async () => {
    fetchInvoiceSchedule.mockResolvedValue([]);
    render(<AccountingPanel study={study} />);
    await screen.findByText(/no billing stages yet/i);
    expect(
      screen.queryByRole("button", { name: /^edit$/i }),
    ).not.toBeInTheDocument();
  });

  // ── Invoices ───────────────────────────────────────────────────────────────

  it("keeps the study's invoices hidden, and un-fetched, until the button is pressed", async () => {
    render(<AccountingPanel study={study} />);
    await screen.findByText("Recognised");

    expect(api.fetchStudyInvoices).not.toHaveBeenCalled();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /show invoices/i }));
    await waitFor(() => expect(api.fetchStudyInvoices).toHaveBeenCalledWith(study.id));
  });

  it("lists an invoice with a link into the real accounting record", async () => {
    (api.fetchStudyInvoices as jest.Mock).mockResolvedValue([makeInvoice()]);
    render(<AccountingPanel study={study} />);

    fireEvent.click(await screen.findByRole("button", { name: /show invoices/i }));

    expect(await screen.findByText("INV/2026/00001")).toBeInTheDocument();
    expect(screen.getByText("$25,000.00")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open →/i })).toHaveAttribute(
      "href",
      "/accounting/invoices/inv-1",
    );
  });

  it("links a credit note to the credit notes page, not the invoices page", async () => {
    (api.fetchStudyInvoices as jest.Mock).mockResolvedValue([
      makeInvoice({
        id: "cn-1",
        number: "CN/2026/00001",
        invoice_type: "out_refund",
        amount_total: "1000.00",
      }),
    ]);
    render(<AccountingPanel study={study} />);

    fireEvent.click(await screen.findByRole("button", { name: /show invoices/i }));

    expect(await screen.findByText("CN/2026/00001")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open →/i })).toHaveAttribute(
      "href",
      "/accounting/credit-notes/cn-1",
    );
  });

  it("says nothing has been invoiced yet, rather than an empty table", async () => {
    render(<AccountingPanel study={study} />);
    fireEvent.click(await screen.findByRole("button", { name: /show invoices/i }));

    expect(
      await screen.findByText(/nothing has been invoiced for this study yet/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("toggles back to hidden on a second click", async () => {
    (api.fetchStudyInvoices as jest.Mock).mockResolvedValue([makeInvoice()]);
    render(<AccountingPanel study={study} />);

    fireEvent.click(await screen.findByRole("button", { name: /show invoices/i }));
    await screen.findByText("INV/2026/00001");

    fireEvent.click(screen.getByRole("button", { name: /hide invoices/i }));
    expect(screen.queryByText("INV/2026/00001")).not.toBeInTheDocument();
  });
});
