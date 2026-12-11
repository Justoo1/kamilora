/**
 * A line item with no product picked used to save just fine ("No product" was
 * a legitimate option, not a placeholder) — this pins the fix: Save stays
 * disabled until every line has one, and the form's own submit guard refuses
 * it too, in case the button is ever bypassed (Enter key, programmatic
 * submit).
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { NewPurchaseOrderContent } from "@/app/(dashboard)/purchase/components/NewPurchaseOrderContent";
import * as purchasing from "@/lib/purchasing";
import * as partners from "@/lib/partners";
import * as products from "@/lib/products";
import * as accounting from "@/lib/accounting";

jest.mock("@/lib/purchasing", () => ({
  ...jest.requireActual("@/lib/purchasing"),
  createPurchaseOrder: jest.fn(),
}));
jest.mock("@/lib/partners", () => ({
  ...jest.requireActual("@/lib/partners"),
  getPartners: jest.fn(),
}));
jest.mock("@/lib/products", () => ({
  ...jest.requireActual("@/lib/products"),
  searchProducts: jest.fn(),
  selectSeller: jest.fn(),
}));
jest.mock("@/lib/accounting", () => ({
  ...jest.requireActual("@/lib/accounting"),
  fetchTaxes: jest.fn(),
}));

const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, back: jest.fn() }),
}));

const getPartners = partners.getPartners as jest.Mock;
const searchProducts = products.searchProducts as jest.Mock;
const selectSeller = products.selectSeller as jest.Mock;
const fetchTaxes = accounting.fetchTaxes as jest.Mock;
const createPurchaseOrder = purchasing.createPurchaseOrder as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  getPartners.mockResolvedValue({
    items: [{ id: "vendor-1", name: "Acme Vendor" }],
    total: 1,
    page: 1,
    size: 100,
    pages: 1,
  });
  searchProducts.mockResolvedValue([
    { variant_id: "prod-1", product_tmpl_id: "tmpl-1", display_name: "Widget", default_code: null, barcode: null },
  ]);
  selectSeller.mockResolvedValue(null);
  fetchTaxes.mockResolvedValue([]);
});

// Neither the Vendor nor the per-line Product picker is associated with its
// label via htmlFor/id, so they aren't reachable through getByLabelText —
// selected by DOM order instead: Vendor, then Currency, then the line's own
// Product select.
function comboboxes() {
  return screen.getAllByRole("combobox");
}

describe("NewPurchaseOrderContent — a line item needs a product", () => {
  it("keeps Save disabled until every line has a product", async () => {
    render(<NewPurchaseOrderContent />);
    await screen.findByRole("option", { name: "Acme Vendor" });

    const [vendorSelect] = comboboxes();
    fireEvent.change(vendorSelect, { target: { value: "vendor-1" } });

    // Qty then Unit Price, both placeholder="0", in that DOM order.
    const priceInput = screen.getAllByPlaceholderText("0")[1];
    fireEvent.change(priceInput, { target: { value: "10" } });

    const saveButton = screen.getByRole("button", { name: /^save$/i });
    // No product picked on the only line yet.
    expect(saveButton).toBeDisabled();

    await screen.findByRole("option", { name: "Widget" });
    const productSelect = comboboxes().at(-1)!;
    fireEvent.change(productSelect, { target: { value: "prod-1" } });

    await waitFor(() => expect(saveButton).not.toBeDisabled());
  });

  it("refuses to submit a line with no product even if the button is bypassed", async () => {
    const { container } = render(<NewPurchaseOrderContent />);
    await screen.findByRole("option", { name: "Acme Vendor" });

    const [vendorSelect] = comboboxes();
    fireEvent.change(vendorSelect, { target: { value: "vendor-1" } });
    fireEvent.change(screen.getByPlaceholderText("Item description"), {
      target: { value: "Hand-typed line, no product" },
    });
    fireEvent.change(screen.getAllByPlaceholderText("0")[1], { target: { value: "10" } });

    // Bypasses the disabled Save button — this is the form's own guard, not
    // just a UI affordance.
    fireEvent.submit(container.querySelector("form")!);

    expect(await screen.findByText(/every line item must have a product/i)).toBeInTheDocument();
    expect(createPurchaseOrder).not.toHaveBeenCalled();
  });
});
