/**
 * Picking a product on an invoice/bill line is optional and only ever fills
 * the description (plus a `product_id` tag for traceability) — it never
 * blocks or replaces the existing free-text description editor. The
 * description field it prefers depends on which side of the document this
 * is: Default's own `description_sale` for Invoices, `description_purchase`
 * for Bills, falling back to the generic description and then the product's
 * name so a pick always fills in something.
 */

import { fireEvent, render, screen } from "@/test-utils";
import { useState } from "react";
import {
  InvoiceLineEditor,
  type LineItem,
} from "@/app/(dashboard)/accounting/invoices/new/components/InvoiceLineEditor";
import type { ProductSearchResult } from "@/lib/products";

// `emptyLine()` calls `crypto.randomUUID()`, which jsdom doesn't implement in
// this test environment — a fixed key does the same job for a single-line
// harness without needing to polyfill a global.
function blankLine(): LineItem {
  return {
    _key: "line-1",
    description: "",
    quantity: "1",
    price_unit: "",
    discount: "",
    account_id: "",
    tax_ids: [],
  };
}

let mockPickResult: Partial<ProductSearchResult> = {};
jest.mock("@/components/shared/ProductCombobox", () => ({
  ProductCombobox: ({
    onSelect,
  }: {
    onSelect: (r: ProductSearchResult) => void;
  }) => (
    <button
      onClick={() =>
        onSelect({
          variant_id: "variant-1",
          product_tmpl_id: "tmpl-1",
          display_name: "Widget",
          default_code: null,
          barcode: null,
          description: null,
          description_sale: null,
          description_purchase: null,
          ...mockPickResult,
        })
      }
    >
      pick-product
    </button>
  ),
}));

function Harness({ productDescriptionField }: { productDescriptionField?: "sale" | "purchase" }) {
  const [lines, setLines] = useState<LineItem[]>([blankLine()]);
  return (
    <InvoiceLineEditor
      lines={lines}
      accounts={[]}
      currency="USD"
      onChange={setLines}
      productDescriptionField={productDescriptionField}
    />
  );
}

function openPicker() {
  fireEvent.click(screen.getByTitle("Fill from a product (optional)"));
}

describe("InvoiceLineEditor — optional product picker", () => {
  beforeEach(() => {
    mockPickResult = {};
  });

  it("is optional: a free-text description works with no product ever picked", () => {
    render(<Harness />);
    expect(
      screen.getByText("Item description — click to edit")
    ).toBeInTheDocument();
    expect(screen.queryByText("Widget")).not.toBeInTheDocument();
  });

  it("fills the description from the product on an invoice (sale side)", () => {
    mockPickResult = { description_sale: "Sale description", description: "Generic description" };
    render(<Harness productDescriptionField="sale" />);
    openPicker();
    fireEvent.click(screen.getByText("pick-product"));
    expect(screen.getByText("Sale description")).toBeInTheDocument();
  });

  it("fills the description from the product on a bill (purchase side)", () => {
    mockPickResult = { description_purchase: "Purchase description", description: "Generic description" };
    render(<Harness productDescriptionField="purchase" />);
    openPicker();
    fireEvent.click(screen.getByText("pick-product"));
    expect(screen.getByText("Purchase description")).toBeInTheDocument();
  });

  it("falls back to the generic description when the preferred field is empty", () => {
    mockPickResult = { description_sale: null, description: "Generic description" };
    render(<Harness productDescriptionField="sale" />);
    openPicker();
    fireEvent.click(screen.getByText("pick-product"));
    expect(screen.getByText("Generic description")).toBeInTheDocument();
  });

  it("falls back to the product's name when it has no description at all", () => {
    mockPickResult = { display_name: "Widget" };
    render(<Harness productDescriptionField="sale" />);
    openPicker();
    fireEvent.click(screen.getByText("pick-product"));
    expect(screen.getByText("Widget")).toBeInTheDocument();
  });
});
