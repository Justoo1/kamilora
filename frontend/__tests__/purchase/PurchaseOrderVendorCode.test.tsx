/**
 * What the vendor calls each product (their code), as the printed RFQ/PO
 * shows it, is on the order's lines in a Vendor Code column, and the column
 * is not there at all when no line has one (2026-11-05).
 */

import { render, screen } from "@/test-utils";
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


const withCode = (code: string | null) => ({
  ...ORDER,
  lines: ORDER.lines.map((line) => ({ ...line, vendor_code: code })),
});

beforeEach(() => {
  jest.clearAllMocks();
});

it("shows each line's vendor code in its own column", async () => {
  getPurchaseOrder.mockResolvedValue(withCode("FSH-1000"));
  render(<PurchaseOrderDetailContent orderId="po-1" />);
  expect(await screen.findByRole("columnheader", { name: "Vendor Code" })).toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "FSH-1000" })).toBeInTheDocument();
});

it("has no Vendor Code column when no line has a code", async () => {
  getPurchaseOrder.mockResolvedValue(withCode(null));
  render(<PurchaseOrderDetailContent orderId="po-1" />);
  await screen.findByRole("columnheader", { name: /description/i });
  expect(screen.queryByRole("columnheader", { name: "Vendor Code" })).not.toBeInTheDocument();
});
