/**
 * Regression test for a cache-invalidation bug: deleting a quotation used to
 * leave the row on screen until the page was hard-refreshed. The cause was
 * `queryKeys.sales.orders()` being invalidated with no arguments — its key
 * still carries a trailing `undefined` params slot, which TanStack Query's
 * partial-key match never matches against the *real*, params-bearing list
 * query actually in the cache. `queryKeys.sales.all()` (a true two-element
 * prefix) is what makes the invalidation actually reach the list.
 *
 * This is exercised end to end with a real `QueryClient` (via
 * `@/test-utils`), not a mocked one — the bug only exists in the interaction
 * between the query keys and TanStack Query's own matching, which a fully
 * mocked cache would hide.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { QuotationsContent } from "@/app/(dashboard)/sales/components/QuotationsContent";
import * as sales from "@/lib/sales";
import type { SaleOrder, Page } from "@/lib/sales";

jest.mock("@/lib/sales", () => ({
  ...jest.requireActual("@/lib/sales"),
  fetchSaleOrders: jest.fn(),
  bulkDeleteSaleOrders: jest.fn(),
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
        groups: [{ app_name: "sales", permissions: ["read", "create", "delete"] }],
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
    state: "draft",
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
    salesperson_id: null,
    salesperson_name: null,
    study_sale: false,
    probability: "50",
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

const fetchSaleOrders = sales.fetchSaleOrders as jest.Mock;
const bulkDeleteSaleOrders = sales.bulkDeleteSaleOrders as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
});

describe("QuotationsContent — delete refreshes the list on its own", () => {
  it("removes the deleted row without a page reload", async () => {
    // First call (initial render): one quotation. Second call (the refetch
    // invalidation should trigger): none — the delete succeeded.
    fetchSaleOrders
      .mockResolvedValueOnce(page([makeOrder()]))
      .mockResolvedValueOnce(page([]));
    bulkDeleteSaleOrders.mockResolvedValue({ deleted: 1 });

    render(<QuotationsContent />);

    expect(await screen.findByText("SO0007")).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/select so0007/i));
    fireEvent.click(await screen.findByRole("button", { name: /delete \(1\)/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^delete$/i }));

    // The row must disappear on its own — no unmount/remount involved, only
    // the mutation's own invalidation driving a refetch.
    await waitFor(() => expect(fetchSaleOrders).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText("SO0007")).not.toBeInTheDocument());
    expect(bulkDeleteSaleOrders).toHaveBeenCalledWith(["order-1"]);
  });
});
