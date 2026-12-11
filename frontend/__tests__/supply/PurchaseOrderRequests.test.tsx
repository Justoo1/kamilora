/**
 * The panel Supply Ordering puts on the purchase order page: each request
 * behind the order, who raised it and the study, as Odoo's PO lines showed.
 * Nothing at all for a reader without Supply Ordering rights.
 */

import { render, screen, waitFor, within } from "@/test-utils";
import { PurchaseOrderRequests } from "@/app/(dashboard)/supply/components/PurchaseOrderRequests";
import * as supply from "@/lib/supply-ordering";

jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  fetchItemRequests: jest.fn(),
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDate: (iso: string) => `fmt:${iso}` }),
}));
let groups: { app_name: string; permissions: string[] }[] = [];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: { status: "authenticated", user: { id: "u1", is_admin: false, groups } },
  }),
}));

const fetchItemRequests = supply.fetchItemRequests as jest.Mock;

const ROW = {
  id: "r7",
  name: "IR00007",
  product_name: "Sprague-Dawley rat, male, 200-250 g",
  quantity: "12.000000",
  requester_name: "Dwight Anderson",
  study_number: "1126-0012",
  study_title: "28-day oral toxicity",
  date_needed: "2026-11-20",
} as supply.ItemRequest;

beforeEach(() => {
  jest.clearAllMocks();
  fetchItemRequests.mockResolvedValue({ items: [ROW], total: 1, page: 1, size: 100, pages: 1 });
});

it("lists the order's requests with requester and study, each linked to its request", async () => {
  groups = [
    { app_name: "purchase", permissions: ["read", "update"] },
    { app_name: "supply_ordering", permissions: ["read", "create", "update", "order"] },
  ];
  render(<PurchaseOrderRequests orderId="po1" />);
  const panel = await screen.findByRole("region", { name: "Item requests on this order" });
  expect(fetchItemRequests).toHaveBeenCalledWith(
    expect.objectContaining({ purchase_order_id: "po1", all: true }),
  );
  expect(within(panel).getByRole("link", { name: "IR00007" })).toHaveAttribute("href", "/supply/requests/r7");
  expect(within(panel).getByText("Dwight Anderson")).toBeInTheDocument();
  expect(within(panel).getByText("1126-0012")).toBeInTheDocument();
  expect(within(panel).getByText("12")).toBeInTheDocument();
  expect(within(panel).getByText("fmt:2026-11-20")).toBeInTheDocument();
});

it("renders nothing, and asks nothing, for a purchase-only reader", async () => {
  groups = [{ app_name: "purchase", permissions: ["read", "update"] }];
  const { container } = render(<PurchaseOrderRequests orderId="po1" />);
  await waitFor(() => expect(container).toBeEmptyDOMElement());
  expect(fetchItemRequests).not.toHaveBeenCalled();
});

it("renders nothing for an order typed by hand, with no requests behind it", async () => {
  groups = [{ app_name: "supply_ordering", permissions: ["read"] }];
  fetchItemRequests.mockResolvedValue({ items: [], total: 0, page: 1, size: 100, pages: 0 });
  const { container } = render(<PurchaseOrderRequests orderId="po1" />);
  await waitFor(() => expect(fetchItemRequests).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});
