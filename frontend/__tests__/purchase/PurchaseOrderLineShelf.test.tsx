/**
 * An RFQ line can name the shelf its goods go to: Inventory's Replenish sets
 * it for a rule watching a sub-shelf (2026-10-20). The order form sends every
 * line back on Save, so it must send the shelf it loaded, or editing the RFQ
 * would quietly send the goods to the receipt's default shelf instead.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { PurchaseOrderDetailContent } from "@/app/(dashboard)/purchase/components/PurchaseOrderDetailContent";
import * as purchasing from "@/lib/purchasing";

jest.mock("@/lib/purchasing", () => ({
  ...jest.requireActual("@/lib/purchasing"),
  getPurchaseOrder: jest.fn(),
  updatePurchaseOrder: jest.fn(),
}));
jest.mock("@/lib/partners", () => ({
  ...jest.requireActual("@/lib/partners"),
  getPartners: jest.fn().mockResolvedValue({ items: [{ id: "vendor-1", name: "Acme Vendor" }] }),
}));
jest.mock("@/lib/products", () => ({
  ...jest.requireActual("@/lib/products"),
  searchProducts: jest.fn().mockResolvedValue([]),
  selectSeller: jest.fn().mockResolvedValue(null),
}));
jest.mock("@/lib/accounting", () => ({
  ...jest.requireActual("@/lib/accounting"),
  fetchTaxes: jest.fn().mockResolvedValue([]),
  fetchJournals: jest.fn().mockResolvedValue([]),
  fetchAccounts: jest.fn().mockResolvedValue([]),
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ decimalAccuracy: 2, formatDate: (iso: string) => iso }),
}));
jest.mock("@/app/(dashboard)/supply/components/PurchaseOrderRequests", () => ({
  PurchaseOrderRequests: () => null,
}));
jest.mock("@/app/(dashboard)/purchase/components/TestSystemIntakeCell", () => ({
  TestSystemIntakeCell: () => null,
}));
jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: ({ resModel, resId }: { resModel: string; resId: string }) => (
    <div data-testid="audit-trail">{`${resModel}:${resId}`}</div>
  ),
}));

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), back: jest.fn() }),
}));

const getPurchaseOrder = purchasing.getPurchaseOrder as jest.Mock;
const updatePurchaseOrder = purchasing.updatePurchaseOrder as jest.Mock;

const ORDER = {
  id: "po-1",
  name: "PO00012",
  state: "draft",
  vendor_id: "vendor-1",
  vendor_name: "Acme Vendor",
  date_order: "2026-10-20",
  date_planned: null,
  currency: "USD",
  note: null,
  amount_untaxed: "24.00",
  amount_tax: "0.00",
  amount_total: "24.00",
  buyer_id: null,
  buyer_name: null,
  receipts: [],
  bills: [],
  lines: [
    {
      id: "line-1",
      sequence: 0,
      product_id: "prod-1",
      product_name: "Widget",
      description: "Widget",
      product_qty: "12.000000",
      price_unit: "2.000000",
      price_subtotal: "24.000000",
      price_tax: "0.000000",
      price_total: "24.000000",
      taxes: [],
      qty_received: "0",
      qty_billed: "0",
      location_dest_id: "bay-3",
    },
  ],
};

beforeEach(() => {
  jest.clearAllMocks();
  getPurchaseOrder.mockResolvedValue(ORDER);
  updatePurchaseOrder.mockResolvedValue(ORDER);
});

it("sends each line's shelf back unchanged when the RFQ is saved", async () => {
  render(<PurchaseOrderDetailContent orderId="po-1" />);

  fireEvent.click(await screen.findByRole("button", { name: /^edit$/i }));
  fireEvent.click(await screen.findByRole("button", { name: /^save$/i }));

  await waitFor(() => expect(updatePurchaseOrder).toHaveBeenCalledTimes(1));
  const [, payload] = updatePurchaseOrder.mock.calls[0];
  expect(payload.lines).toEqual([
    expect.objectContaining({ product_id: "prod-1", location_dest_id: "bay-3" }),
  ]);
});

it("shows the order's Audit Trail and refreshes it after a save", async () => {
  /* Nii, 2026-10-20: "lets add the audit trail on purchase". */
  const heard = jest.fn();
  window.addEventListener("synapse:chatter", heard);
  render(<PurchaseOrderDetailContent orderId="po-1" />);

  expect(await screen.findByTestId("audit-trail")).toHaveTextContent("purchase.order:po-1");

  fireEvent.click(await screen.findByRole("button", { name: /^edit$/i }));
  fireEvent.click(await screen.findByRole("button", { name: /^save$/i }));
  await waitFor(() => expect(heard).toHaveBeenCalled());
  const detail = (heard.mock.calls[0][0] as CustomEvent).detail;
  expect(detail).toEqual({ res_model: "purchase.order", res_id: "po-1" });
  window.removeEventListener("synapse:chatter", heard);
});
