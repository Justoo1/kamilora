/**
 * Quotation outcomes on the list (CRM rebuild, layer A, stage A1).
 *
 * Two things the sales team will lean on every day:
 *  - the working filters (status, mine, ≥ 70 %, hide grants) must reach the
 *    API as the right parameters, and must *not* be sent when they are off —
 *    an always-on `mine` would quietly hide colleagues' quotations;
 *  - bulk Mark Lost must demand a reason and send exactly the selected ids.
 *
 * Rendered with a real QueryClient (`@/test-utils`) so the mutation's own
 * invalidation is what refreshes the rows, as in the delete regression test.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { QuotationsContent } from "@/app/(dashboard)/sales/components/QuotationsContent";
import * as sales from "@/lib/sales";
import type { SaleOrder, Page, SaleLostReason } from "@/lib/sales";

jest.mock("@/lib/sales", () => ({
  ...jest.requireActual("@/lib/sales"),
  fetchSaleOrders: jest.fn(),
  bulkDeleteSaleOrders: jest.fn(),
  bulkMarkSaleOrdersLost: jest.fn(),
  fetchLostReasons: jest.fn(),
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
        groups: [{ app_name: "sales", permissions: ["read", "create", "update"] }],
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

function makeOrder(overrides: Partial<SaleOrder> = {}): SaleOrder {
  return {
    id: "order-1",
    name: "SO0007",
    state: "sent",
    partner_id: "partner-1",
    partner_name: "Acme Pharma",
    date_order: "2026-01-15",
    validity_date: null,
    is_locked: false,
    note: null,
    amount_untaxed: "1000.00",
    amount_tax: "0.00",
    amount_total: "1000.00",
    currency: "USD",
    invoice_status: "nothing",
    invoice_id: null,
    invoice_number: null,
    salesperson_id: "user-1",
    salesperson_name: "Test Sales",
    study_sale: false,
    probability: "70",
    won_at: null,
    lost_at: null,
    lost_reason_id: null,
    lost_reason_name: null,
    lost_from_state: null,
    additional_info: null,
    client_reference: null,
    payment_terms: null,
    tags: [],
    lines: [],
    invoice_schedule_lines: [],
    ...overrides,
  };
}

function page(items: SaleOrder[]): Page<SaleOrder> {
  return { items, total: items.length, page: 1, size: 20, pages: 1 };
}

const reasons: SaleLostReason[] = [
  { id: "reason-1", name: "Too expensive", is_active: true, usage_count: 0 },
  { id: "reason-2", name: "Client Not Responding to Us", is_active: true, usage_count: 3 },
];

const fetchSaleOrders = sales.fetchSaleOrders as jest.Mock;
const bulkMarkSaleOrdersLost = sales.bulkMarkSaleOrdersLost as jest.Mock;
const fetchLostReasons = sales.fetchLostReasons as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  fetchLostReasons.mockResolvedValue(reasons);
});

describe("QuotationsContent — working filters", () => {
  it("opens on open quotations only, with none of the optional filters sent", async () => {
    fetchSaleOrders.mockResolvedValue(page([makeOrder()]));
    render(<QuotationsContent />);
    expect(await screen.findByText("SO0007")).toBeInTheDocument();

    const params = fetchSaleOrders.mock.calls[0][0];
    expect(params.state).toEqual(["draft", "sent"]);
    expect(params).not.toHaveProperty("mine");
    expect(params).not.toHaveProperty("min_probability");
    expect(params).not.toHaveProperty("without_tag");
  });

  it("sends mine, the probability floor and the grant exclusion when toggled on", async () => {
    fetchSaleOrders.mockResolvedValue(page([makeOrder()]));
    render(<QuotationsContent />);
    await screen.findByText("SO0007");

    fireEvent.click(screen.getByRole("button", { name: "Mine" }));
    fireEvent.click(screen.getByRole("button", { name: "≥ 70 %" }));
    fireEvent.click(screen.getByRole("button", { name: "Hide grants" }));

    await waitFor(() => {
      const last = fetchSaleOrders.mock.calls.at(-1)[0];
      expect(last.mine).toBe(true);
      expect(last.min_probability).toBe(70);
      expect(last.without_tag).toBe("GRANT");
    });

    // Off again means absent, not `false`.
    fireEvent.click(screen.getByRole("button", { name: "Mine" }));
    await waitFor(() => {
      const last = fetchSaleOrders.mock.calls.at(-1)[0];
      expect(last).not.toHaveProperty("mine");
      expect(last.min_probability).toBe(70);
    });
  });

  it("shows lost quotations only when the status filter asks for them, with their reason", async () => {
    fetchSaleOrders.mockResolvedValue(
      page([makeOrder({ id: "lost-1", name: "SO0009", state: "lost", probability: "0", lost_reason_name: "Too expensive" })]),
    );
    render(<QuotationsContent />);
    await screen.findByText("SO0007").catch(() => undefined);

    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "lost" } });
    await waitFor(() => {
      expect(fetchSaleOrders.mock.calls.at(-1)[0].state).toEqual(["lost"]);
    });
    expect(await screen.findByText("SO0009")).toBeInTheDocument();
    expect(screen.getByText("Too expensive")).toBeInTheDocument();
    expect(screen.getByText("0%")).toBeInTheDocument();
  });
});

describe("QuotationsContent — bulk Mark Lost", () => {
  it("needs a reason and sends exactly the selected quotations", async () => {
    fetchSaleOrders
      .mockResolvedValueOnce(page([makeOrder(), makeOrder({ id: "order-2", name: "SO0008", state: "draft", probability: "50" })]))
      .mockResolvedValue(page([makeOrder({ id: "order-2", name: "SO0008", state: "draft", probability: "50" })]));
    bulkMarkSaleOrdersLost.mockResolvedValue({ marked: 1 });

    render(<QuotationsContent />);
    expect(await screen.findByText("SO0007")).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/select so0007/i));
    fireEvent.click(await screen.findByRole("button", { name: /mark lost \(1\)/i }));

    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: /^mark lost$/i });
    // No reason picked yet → cannot confirm.
    expect(confirm).toBeDisabled();

    // jsdom only takes a <select> value that matches a rendered option, so
    // the reasons must have loaded before one is picked.
    await within(dialog).findByRole("option", { name: "Client Not Responding to Us" });
    fireEvent.change(within(dialog).getByLabelText(/reason/i), { target: { value: "reason-2" } });
    fireEvent.change(within(dialog).getByLabelText(/note/i), { target: { value: "Went quiet after the call." } });
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);

    await waitFor(() =>
      expect(bulkMarkSaleOrdersLost).toHaveBeenCalledWith(["order-1"], {
        lost_reason_id: "reason-2",
        note: "Went quiet after the call.",
      }),
    );
    // The invalidation refetches; the lost row drops out of the open list.
    await waitFor(() => expect(fetchSaleOrders).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText("SO0007")).not.toBeInTheDocument());
    expect(screen.getByText("SO0008")).toBeInTheDocument();
  });

  it("refuses to open the dialog when a lost quotation is in the selection", async () => {
    fetchSaleOrders.mockResolvedValue(
      page([makeOrder({ id: "lost-1", name: "SO0009", state: "lost", probability: "0", lost_reason_name: "Too expensive" })]),
    );
    render(<QuotationsContent />);
    fireEvent.change(await screen.findByLabelText("Status"), { target: { value: "lost" } });
    await screen.findByText("SO0009");

    fireEvent.click(screen.getByLabelText(/select so0009/i));
    const button = await screen.findByRole("button", { name: /mark lost \(1\)/i });
    expect(button).toBeDisabled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
