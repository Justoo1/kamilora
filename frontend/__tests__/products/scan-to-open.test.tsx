import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { ProductListContent } from "@/app/(dashboard)/products/components/ProductListContent";

/**
 * Scan a box, open its product (NAP-190).
 *
 * Navigating rather than filtering, unlike Inventory Adjustments: a product has
 * exactly one page, so there is nothing to choose between.
 */

const push = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ push, replace: jest.fn() })),
  usePathname: jest.fn(() => "/products"),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: true, groups: [] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/lib/products", () => {
  const actual = jest.requireActual("@/lib/products");
  return {
    ...actual,
    fetchProductTemplates: jest.fn(),
    fetchProductCategories: jest.fn(),
    fetchProductTemplateGroups: jest.fn(),
  };
});

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return { ...actual, resolveScan: jest.fn() };
});

import {
  fetchProductTemplateGroups,
  fetchProductCategories,
  fetchProductTemplates,
} from "@/lib/products";
import { resolveScan } from "@/lib/inventory";

const PRODUCT = {
  code: "VRN",
  kind: "product",
  id: "v1",
  label: "Varnish",
  product_id: "v1",
  product_tmpl_id: "t1",
  product_name: "Varnish",
  tracking: "none",
  archived: false,
};

const SHELF = {
  code: "BAY-3",
  kind: "location",
  id: "l2",
  label: "WH/Stock/Bay 3",
  product_id: null,
  product_tmpl_id: null,
};

beforeEach(() => {
  jest.clearAllMocks();
  (fetchProductTemplates as jest.Mock).mockResolvedValue({
    items: [],
    total: 0,
    page: 1,
    size: 20,
    pages: 0,
  });
  // The component spreads this straight into a Map, so a bare array it is.
  (fetchProductCategories as jest.Mock).mockResolvedValue([]);
  (fetchProductTemplateGroups as jest.Mock).mockResolvedValue([]);
});

async function openScanBox() {
  render(<ProductListContent />);
  const toggle = await screen.findByRole("button", { name: /^scan$/i });
  fireEvent.click(toggle);
  return screen.findByLabelText("Scan a barcode");
}

it("hides the scan box until asked for it", async () => {
  render(<ProductListContent />);
  await screen.findByRole("button", { name: /^scan$/i });

  // A permanent scan box would take the focus on every page load, and this
  // list is browsed with a mouse.
  expect(screen.queryByLabelText("Scan a barcode")).not.toBeInTheDocument();
});

it("opens the scanned product by its template", async () => {
  (resolveScan as jest.Mock).mockResolvedValue(PRODUCT);
  const input = await openScanBox();

  fireEvent.change(input, { target: { value: "VRN" } });
  fireEvent.keyDown(input, { key: "Enter" });

  await waitFor(() => expect(push).toHaveBeenCalledWith("/products/t1"));
});

it("opens the product a batch label belongs to", async () => {
  (resolveScan as jest.Mock).mockResolvedValue({
    ...PRODUCT,
    kind: "lot",
    id: "lot1",
    label: "A-100",
  });
  const input = await openScanBox();

  fireEvent.change(input, { target: { value: "A-100" } });
  fireEvent.keyDown(input, { key: "Enter" });

  // The person holding the box wants the product either way.
  await waitFor(() => expect(push).toHaveBeenCalledWith("/products/t1"));
});

it("says what to scan instead of navigating nowhere on a shelf", async () => {
  (resolveScan as jest.Mock).mockResolvedValue(SHELF);
  const input = await openScanBox();

  fireEvent.change(input, { target: { value: "BAY-3" } });
  fireEvent.keyDown(input, { key: "Enter" });

  expect(
    await screen.findByText(/scan a product or a batch label/i),
  ).toBeInTheDocument();
  expect(push).not.toHaveBeenCalled();
});

// ── List layout (ERPNext language) ───────────────────────────────────────────

/* Nii, 2026-10-22: "the default columns should be Product name, reference,
   cost, quantity on hand … the 5 of 5 figure there, i think should be
   removed." The pager below already says how many there are. */
it("opens on Product, Reference, Cost and Quantity on Hand, counted by the pager alone", async () => {
  (fetchProductTemplates as jest.Mock).mockResolvedValue({
    items: [
      {
        id: "t1",
        name: "Varnish",
        display_name: "Varnish",
        type: "consu",
        active: true,
        list_price: "10",
        standard_price: "4",
        product_variant_count: 1,
        categ_id: null,
        default_code: "VRN",
        is_storable: true,
        qty_available: "12",
      },
    ],
    total: 42,
    page: 1,
    size: 25,
    pages: 2,
  });
  // A choice saved before the new defaults is let go, once.
  localStorage.setItem("kamilora_products_cols", JSON.stringify(["name", "list_price", "barcode"]));

  render(<ProductListContent />);

  await screen.findByText("Varnish");
  const headings = screen.getAllByRole("columnheader").map((h) => h.textContent?.trim()).filter(Boolean);
  expect(headings).toEqual(["Product", "Reference", "Cost", "Quantity on Hand"]);
  expect(screen.queryByText("1 of 42")).not.toBeInTheDocument();
  expect(screen.getByText("1–25 of 42")).toBeInTheDocument();
  expect(localStorage.getItem("kamilora_products_cols")).toBeNull();
});

it("offers page sizes as chips and refetches on the new size", async () => {
  render(<ProductListContent />);
  await screen.findByRole("button", { name: /^scan$/i });

  const hundred = screen.getByRole("button", { name: "100" });
  expect(screen.getByRole("button", { name: "25" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  fireEvent.click(hundred);

  await waitFor(() =>
    expect(fetchProductTemplates).toHaveBeenCalledWith(
      expect.objectContaining({ size: 100, page: 1 }),
    ),
  );
});

it("goes back to page one when the size changes", async () => {
  (fetchProductTemplates as jest.Mock).mockResolvedValue({
    items: [],
    total: 300,
    page: 1,
    size: 25,
    pages: 12,
  });
  render(<ProductListContent />);
  await screen.findByRole("button", { name: /next page/i });

  fireEvent.click(screen.getByRole("button", { name: /next page/i }));
  await waitFor(() =>
    expect(fetchProductTemplates).toHaveBeenCalledWith(
      expect.objectContaining({ page: 2 }),
    ),
  );

  fireEvent.click(screen.getByRole("button", { name: "50" }));

  // Staying on page 9 of a list that just got shorter is how you land on an
  // empty screen with no idea why.
  await waitFor(() =>
    expect(fetchProductTemplates).toHaveBeenCalledWith(
      expect.objectContaining({ size: 50, page: 1 }),
    ),
  );
});
