/**
 * The sale order on the new-study form.
 *
 * A study originates from a confirmed order and takes its client and its agreed
 * value from it. The form's job is to make that visible before the study is
 * created rather than letting somebody discover it afterwards — and to offer
 * only orders that have stopped moving.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import NewStudyPage from "@/app/(dashboard)/study-radar/studies/new/page";
import * as sales from "@/lib/sales";
import * as api from "@/lib/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  createStudy: jest.fn(),
  fetchReferenceValues: jest.fn(),
}));

jest.mock("@/lib/sales", () => ({
  ...jest.requireActual("@/lib/sales"),
  fetchSaleOrders: jest.fn(),
}));

const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  usePathname: () => "/study-radar/studies/new",
  useSearchParams: () => new URLSearchParams(),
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
        groups: [
          { app_name: "study_radar", permissions: ["read", "create"] },
        ],
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

const CONFIRMED = {
  id: "order-1",
  name: "SO0007",
  state: "sale",
  partner_id: "partner-1",
  partner_name: "Acme Pharma",
  date_order: "2026-01-15",
  validity_date: null,
  is_locked: false,
  note: null,
  amount_untaxed: "120000.00",
  amount_tax: "5000.00",
  amount_total: "125000.00",
  currency: "USD",
  invoice_status: "nothing",
  invoice_id: null,
  invoice_number: null,
  salesperson_id: null,
  salesperson_name: null,
  lines: [],
};

const fetchSaleOrders = sales.fetchSaleOrders as jest.Mock;
const createStudy = api.createStudy as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  (api.fetchReferenceValues as jest.Mock).mockResolvedValue([]);
  fetchSaleOrders.mockResolvedValue({
    items: [CONFIRMED],
    total: 1,
    page: 1,
    size: 100,
    pages: 1,
  });
});

describe("New study — sale order", () => {
  it("asks the API for confirmed, study-sale orders only", async () => {
    // A draft quotation's value and even its customer can still change; a
    // plain order carries no Invoice Schedule to build a billing schedule
    // from, and must not be pickable here by accident.
    render(<NewStudyPage />);
    await waitFor(() => expect(fetchSaleOrders).toHaveBeenCalled());
    expect(fetchSaleOrders.mock.calls[0][0]).toEqual(
      expect.objectContaining({ state: "sale", study_sale: true }),
    );
  });

  it("explains why only confirmed orders appear", async () => {
    render(<NewStudyPage />);
    expect(
      await screen.findByText(/only confirmed orders are listed/i),
    ).toBeInTheDocument();
  });

  it("lists an order with its customer and total", async () => {
    render(<NewStudyPage />);
    const picker = await screen.findByLabelText(/confirmed order/i);
    await waitFor(() =>
      expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1),
    );
    expect(
      within(picker).getByRole("option", { name: /SO0007.*Acme Pharma/ }),
    ).toBeInTheDocument();
  });

  it("shows what choosing an order will derive, before creating anything", async () => {
    // Discovering the client and the value on the detail page afterwards is the
    // version of this that generates support tickets.
    render(<NewStudyPage />);
    const picker = await screen.findByLabelText(/confirmed order/i);
    await waitFor(() =>
      expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1),
    );

    fireEvent.change(picker, { target: { value: "order-1" } });

    // Scoped to the summary: the customer's name is also in the option that was
    // just selected, which is not what this test is about.
    const summary = screen
      .getByText(/both are taken from the order/i)
      .closest("div")!.parentElement!;
    expect(within(summary).getByText(/Acme Pharma/)).toBeInTheDocument();
    expect(within(summary).getByText("$125,000.00")).toBeInTheDocument();
  });

  it("sends the order with the study", async () => {
    createStudy.mockResolvedValue({ id: "study-1" });
    render(<NewStudyPage />);

    fireEvent.change(screen.getByLabelText(/study title/i), {
      target: { value: "28-day oral tox" },
    });
    const picker = await screen.findByLabelText(/confirmed order/i);
    await waitFor(() =>
      expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1),
    );
    fireEvent.change(picker, { target: { value: "order-1" } });
    fireEvent.click(screen.getByRole("button", { name: /create study/i }));

    await waitFor(() => expect(createStudy).toHaveBeenCalled());
    expect(createStudy.mock.calls[0][0]).toEqual(
      expect.objectContaining({
        title: "28-day oral tox",
        sale_order_id: "order-1",
      }),
    );
  });

  it("lets an enquiry be recorded with no order at all", async () => {
    // The legacy field was `required=True`, which made an enquiry unrecordable
    // until sales had raised a quotation.
    createStudy.mockResolvedValue({ id: "study-1" });
    render(<NewStudyPage />);

    fireEvent.change(screen.getByLabelText(/study title/i), {
      target: { value: "Just an enquiry" },
    });
    fireEvent.click(screen.getByRole("button", { name: /create study/i }));

    await waitFor(() => expect(createStudy).toHaveBeenCalled());
    expect(createStudy.mock.calls[0][0].sale_order_id).toBeUndefined();
  });

  it("says an order can be attached later", async () => {
    render(<NewStudyPage />);
    expect(
      await screen.findByText(/can be recorded without one and attached later/i),
    ).toBeInTheDocument();
  });
});

