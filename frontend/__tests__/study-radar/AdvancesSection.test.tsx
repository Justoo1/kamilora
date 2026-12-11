/**
 * Customer advances, against a mocked data layer.
 *
 * The behaviour worth pinning is the part that keeps the money straight: the
 * receipt offers liability accounts rather than revenue ones, applying more
 * than remains is refused before it is sent, and the two ways of applying an
 * advance ask for different accounts.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AdvancesSection } from "@/components/study-radar/AdvancesSection";
import * as accounting from "@/lib/accounting";
import * as api from "@/lib/study-radar";
import type { CustomerAdvance } from "@/lib/study-radar";
import { makeFullStudy } from "@/test-fixtures/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchAdvances: jest.fn(),
  fetchInvoiceSchedule: jest.fn(),
  recordAdvance: jest.fn(),
  applyAdvance: jest.fn(),
  closeAdvance: jest.fn(),
}));

jest.mock("@/lib/accounting", () => ({
  ...jest.requireActual("@/lib/accounting"),
  fetchJournals: jest.fn(),
  fetchAccounts: jest.fn(),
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
    {
      app_name: "study_radar",
      permissions: ["read", "view_financials", ...permissions],
    },
  ];
}

function makeAdvance(overrides: Partial<CustomerAdvance> = {}): CustomerAdvance {
  return {
    id: "adv-1",
    study_id: "11111111-1111-1111-1111-111111111111",
    partner_id: "partner-1",
    amount: "30000.00",
    currency: "USD",
    received_date: "2026-06-15",
    reference: "Wire 4471",
    liability_account_id: "acc-liab",
    move_id: "move-1",
    remaining_balance: "30000.00",
    status: "open",
    notes: null,
    version: 1,
    applications: [],
    ...overrides,
  };
}

const study = makeFullStudy();

const fetchAdvances = api.fetchAdvances as jest.Mock;
const recordAdvance = api.recordAdvance as jest.Mock;
const applyAdvance = api.applyAdvance as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  withVerbs("manage_costing");
  fetchAdvances.mockResolvedValue([]);
  (api.fetchInvoiceSchedule as jest.Mock).mockResolvedValue([]);
  (accounting.fetchJournals as jest.Mock).mockResolvedValue([
    { id: "j-bank", code: "BNK", name: "Bank", type: "bank" },
  ]);
  (accounting.fetchAccounts as jest.Mock).mockResolvedValue([
    { id: "acc-bank", code: "1010", name: "Bank", type: "asset", is_active: true },
    {
      id: "acc-liab",
      code: "2200",
      name: "Customer Deposits",
      type: "liability",
      is_active: true,
    },
    {
      id: "acc-rev",
      code: "4000",
      name: "Study Revenue",
      type: "income",
      is_active: true,
    },
  ]);
});

describe("AdvancesSection", () => {
  it("explains the distinction when there is nothing to show", async () => {
    // Worth saying out loud: an advance is real money held, not the "deferred"
    // figure inferred from the revenue variance.
    render(<AdvancesSection study={study} currency="USD" />);
    expect(await screen.findByText(/no advances received/i)).toBeInTheDocument();
    expect(
      screen.getByText(/rather than inferred from the revenue variance/i),
    ).toBeInTheDocument();
  });

  it("shows what has been received and what is left of it", async () => {
    fetchAdvances.mockResolvedValue([
      makeAdvance({ remaining_balance: "18000.00", status: "partially_applied" }),
    ]);
    render(<AdvancesSection study={study} currency="USD" />);

    const row = (await screen.findByText("Wire 4471")).closest("tr")!;
    expect(within(row).getByText("$30,000.00")).toBeInTheDocument();
    expect(within(row).getByText("$18,000.00")).toBeInTheDocument();
    expect(within(row).getByText("Part applied")).toBeInTheDocument();
  });

  it("offers liability accounts for the receipt, never revenue ones", async () => {
    // The mistake spec 9.3 exists to prevent. Crediting income on arrival turns
    // a liability into revenue that has not been earned.
    render(<AdvancesSection study={study} currency="USD" />);
    fireEvent.click(
      await screen.findByRole("button", { name: /record an advance/i }),
    );

    const deposits = await screen.findByLabelText(/customer deposits \(credit\)/i);
    // The accounts load asynchronously, so wait for the list to populate rather
    // than asserting on a picker that still only holds its placeholder.
    await waitFor(() =>
      expect(within(deposits).getAllByRole("option").length).toBeGreaterThan(1),
    );
    const labels = within(deposits)
      .getAllByRole("option")
      .map((o) => o.textContent);
    expect(labels).toContain("2200 — Customer Deposits");
    expect(labels).not.toContain("4000 — Study Revenue");
  });

  it("posts the receipt with the accounts it was given", async () => {
    recordAdvance.mockResolvedValue(makeAdvance());
    render(<AdvancesSection study={study} currency="USD" />);
    fireEvent.click(
      await screen.findByRole("button", { name: /record an advance/i }),
    );

    const bank = await screen.findByLabelText(/bank account \(debit\)/i);
    await waitFor(() =>
      expect(within(bank).getAllByRole("option").length).toBeGreaterThan(1),
    );

    fireEvent.change(screen.getByLabelText(/amount/i), {
      target: { value: "30000" },
    });
    fireEvent.change(screen.getByLabelText(/bank account \(debit\)/i), {
      target: { value: "acc-bank" },
    });
    fireEvent.change(screen.getByLabelText(/customer deposits \(credit\)/i), {
      target: { value: "acc-liab" },
    });
    fireEvent.change(screen.getByLabelText(/^journal/i), {
      target: { value: "j-bank" },
    });
    fireEvent.click(screen.getByRole("button", { name: /record and post/i }));

    await waitFor(() =>
      expect(recordAdvance).toHaveBeenCalledWith(
        expect.objectContaining({
          study_id: study.id,
          amount: "30000",
          bank_account_id: "acc-bank",
          liability_account_id: "acc-liab",
        }),
      ),
    );
  });

  // ── Applying ───────────────────────────────────────────────────────────────

  it("refuses to send an application larger than the remaining balance", async () => {
    // The server refuses too, with a 409 naming the balance. Catching it here
    // saves a round trip and says the same thing.
    fetchAdvances.mockResolvedValue([
      makeAdvance({ remaining_balance: "5000.00" }),
    ]);
    render(<AdvancesSection study={study} currency="USD" />);
    fireEvent.click(await screen.findByRole("button", { name: /apply/i }));

    fireEvent.change(screen.getByLabelText(/^amount/i), {
      target: { value: "5000.01" },
    });
    expect(screen.getByText(/only \$5,000.00 is unapplied/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /apply and post/i })).toBeDisabled();
  });

  it("asks for an invoice when settling one, and a revenue account when not", async () => {
    fetchAdvances.mockResolvedValue([makeAdvance()]);
    (api.fetchInvoiceSchedule as jest.Mock).mockResolvedValue([
      {
        id: "isc-1",
        study_id: study.id,
        template_id: "tpl-1",
        change_order_id: null,
        name: "On Award",
        percentage: "20.00",
        amount_to_invoice: "25000.00",
        status_to_invoice_at_id: null,
        needs_invoicing: false,
        invoice_id: "inv-1",
        estimated_date: null,
        start_date: null,
        completion_date: null,
        sequence: 10,
        notes: null,
        version: 1,
      },
    ]);
    render(<AdvancesSection study={study} currency="USD" />);
    fireEvent.click(await screen.findByRole("button", { name: /apply/i }));

    // Settling an invoice: an invoice picker, no revenue account.
    expect(await screen.findByLabelText(/^invoice/i)).toBeInTheDocument();
    expect(
      screen.queryByLabelText(/revenue account \(credit\)/i),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: /recognise as revenue/i }));

    // Recognising directly: the other way round. The two credit different
    // accounts, which is why the API keeps them mutually exclusive.
    expect(
      screen.getByLabelText(/revenue account \(credit\)/i),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(/^invoice/i)).not.toBeInTheDocument();
  });

  it("sends a direct recognition with its revenue account and no invoice", async () => {
    fetchAdvances.mockResolvedValue([makeAdvance()]);
    applyAdvance.mockResolvedValue(makeAdvance({ remaining_balance: "20000.00" }));
    render(<AdvancesSection study={study} currency="USD" />);
    fireEvent.click(await screen.findByRole("button", { name: /apply/i }));

    fireEvent.click(screen.getByRole("radio", { name: /recognise as revenue/i }));

    const revenue = await screen.findByLabelText(/revenue account \(credit\)/i);
    await waitFor(() =>
      expect(within(revenue).getAllByRole("option").length).toBeGreaterThan(1),
    );

    fireEvent.change(screen.getByLabelText(/^amount/i), {
      target: { value: "10000" },
    });
    fireEvent.change(screen.getByLabelText(/revenue account \(credit\)/i), {
      target: { value: "acc-rev" },
    });
    fireEvent.change(screen.getByLabelText(/^journal/i), {
      target: { value: "j-bank" },
    });
    fireEvent.click(screen.getByRole("button", { name: /apply and post/i }));

    await waitFor(() =>
      expect(applyAdvance).toHaveBeenCalledWith(
        "adv-1",
        expect.objectContaining({
          applied_to: "direct_recognition",
          amount: "10000",
          revenue_account_id: "acc-rev",
          invoice_id: null,
        }),
      ),
    );
  });

  it("says when nothing on the study has been invoiced yet", async () => {
    fetchAdvances.mockResolvedValue([makeAdvance()]);
    render(<AdvancesSection study={study} currency="USD" />);
    fireEvent.click(await screen.findByRole("button", { name: /apply/i }));
    expect(
      await screen.findByText(/nothing on this study has been invoiced yet/i),
    ).toBeInTheDocument();
  });

  // ── State and permissions ──────────────────────────────────────────────────

  it("offers no actions on a fully applied advance", async () => {
    fetchAdvances.mockResolvedValue([
      makeAdvance({ remaining_balance: "0.00", status: "applied" }),
    ]);
    render(<AdvancesSection study={study} currency="USD" />);
    await screen.findByText("Wire 4471");
    expect(screen.queryByRole("button", { name: /^apply$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^close$/i })).not.toBeInTheDocument();
  });

  it("offers no actions on a closed one", async () => {
    fetchAdvances.mockResolvedValue([
      makeAdvance({ status: "closed" }),
    ]);
    render(<AdvancesSection study={study} currency="USD" />);
    expect(await screen.findByText("Closed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^apply$/i })).not.toBeInTheDocument();
  });

  it("lets a reader see the money without moving it", async () => {
    withVerbs();
    fetchAdvances.mockResolvedValue([makeAdvance()]);
    render(<AdvancesSection study={study} currency="USD" />);

    expect(await screen.findByText("Wire 4471")).toBeInTheDocument();
    for (const name of [/record an advance/i, /^apply$/i, /^close$/i]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });
});
