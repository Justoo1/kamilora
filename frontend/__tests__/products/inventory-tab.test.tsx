import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { ProductTemplateForm } from "@/app/(dashboard)/products/components/ProductTemplateForm";
import type { ProductTemplate } from "@/lib/products";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/products/p1"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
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
    fetchProductCategories: jest.fn(() => Promise.resolve([])),
    fetchUoMs: jest.fn(() => Promise.resolve({ items: [] })),
    getProductSettings: jest.fn(() => Promise.resolve({ id: "s1" })),
    listTemplateImages: jest.fn(() => Promise.resolve([])),
    createProductTemplate: jest.fn(),
    updateProductTemplate: jest.fn(),
    deleteProductTemplate: jest.fn(),
    archiveProductTemplate: jest.fn(),
  };
});

jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: () => null,
}));

import { updateProductTemplate } from "@/lib/products";

const TEMPLATE = {
  id: "p1",
  name: "Varnish",
  display_name: "Varnish",
  type: "consu",
  is_storable: false,
  tracking: "none",
  list_price: "10.00",
  lst_price: "10.00",
  sequence: 1,
  description: null,
  description_purchase: null,
  description_sale: null,
  uom_id: "u1",
  uom_po_id: "u1",
  categ_id: null,
  sale_ok: true,
  purchase_ok: true,
  active: true,
  currency: "USD",
  color: null,
  has_configurable_attributes: false,
  taxes: [],
  product_variant_count: 1,
  default_code: null,
  barcode: null,
  standard_price: "5.00",
  volume: 0,
  weight: 0,
  volume_uom_name: "m³",
  weight_uom_name: "kg",
  pricelist_item_count: 0,
  qty_available: "0",
  incoming_qty: "0",
  outgoing_qty: "0",
  virtual_available: "0",
} as unknown as ProductTemplate;

// `role="tab"`, not `button` — the ERPNext-style TabRow uses proper tablist
// semantics, which is what a screen reader needs to announce "tab 3 of 6".
const openInventoryTab = () =>
  fireEvent.click(screen.getByRole("tab", { name: /^inventory$/i }));

const startEditing = () =>
  fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));

beforeEach(() => jest.clearAllMocks());

it("shows the Track Inventory switch instead of the old placeholder", () => {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  openInventoryTab();

  expect(screen.getByText("Track Inventory")).toBeInTheDocument();
  expect(
    screen.queryByText(/Inventory options arrive with the Inventory module/i),
  ).not.toBeInTheDocument();
});

it("hides the granularity picker until inventory is tracked", () => {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  openInventoryTab();

  expect(screen.queryByLabelText(/track by/i)).not.toBeInTheDocument();
});

it("reveals By Quantity as the default once tracking is switched on", () => {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  startEditing();
  openInventoryTab();

  fireEvent.click(screen.getByRole("checkbox"));

  const select = screen.getByLabelText(/track by/i) as HTMLSelectElement;
  expect(select.value).toBe("none");
});

it("says what choosing lots will ask of the operator", () => {
  // This used to assert lots were "still counted by quantity for now". They
  // are counted per batch since NAP-186, so the caption now warns what the
  // choice demands instead of describing a limitation that no longer exists.
  render(
    <ProductTemplateForm
      mode="edit"
      template={{ ...TEMPLATE, is_storable: true, tracking: "lot" }}
    />,
  );
  startEditing();
  openInventoryTab();

  expect(screen.getByText(/will ask which batch/i)).toBeInTheDocument();
  expect(
    screen.queryByText(/still counted by quantity/i),
  ).not.toBeInTheDocument();
});

it("warns that a serial is tracked one unit at a time", () => {
  render(
    <ProductTemplateForm
      mode="edit"
      template={{ ...TEMPLATE, is_storable: true, tracking: "serial" }}
    />,
  );
  startEditing();
  openInventoryTab();

  expect(screen.getByText(/one line per\s+serial number/i)).toBeInTheDocument();
});

it("says nothing extra for a by-quantity product", () => {
  render(
    <ProductTemplateForm
      mode="edit"
      template={{ ...TEMPLATE, is_storable: true, tracking: "none" }}
    />,
  );
  startEditing();
  openInventoryTab();

  expect(screen.queryByText(/will ask which batch/i)).not.toBeInTheDocument();
});

it("saves is_storable and tracking together", async () => {
  (updateProductTemplate as jest.Mock).mockResolvedValue({
    ...TEMPLATE,
    is_storable: true,
  });

  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  startEditing();
  openInventoryTab();

  fireEvent.click(screen.getByRole("checkbox"));
  /* "lot", not "serial" — serial can no longer be newly chosen (NAP-214), and
     a fireEvent.change to a value with no matching option silently sets "",
     which is how this test started asserting against an empty string. */
  fireEvent.change(screen.getByLabelText(/track by/i), {
    target: { value: "lot" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

  await waitFor(() =>
    expect(updateProductTemplate).toHaveBeenCalledWith(
      "p1",
      expect.objectContaining({ is_storable: true, tracking: "lot" }),
    ),
  );
});

it("tells a service product it has nothing to stock", () => {
  render(
    <ProductTemplateForm
      mode="edit"
      template={{ ...TEMPLATE, type: "service" }}
    />,
  );
  openInventoryTab();

  expect(screen.getByText(/a service has nothing to stock/i)).toBeInTheDocument();
  expect(screen.queryByText("Track Inventory")).not.toBeInTheDocument();
});

it("clears stock config when the type is switched to Service", async () => {
  (updateProductTemplate as jest.Mock).mockResolvedValue(TEMPLATE);

  render(
    <ProductTemplateForm
      mode="edit"
      template={{ ...TEMPLATE, is_storable: true, tracking: "lot" }}
    />,
  );
  startEditing();

  // General tab is open by default — flip the product type there.
  fireEvent.change(screen.getByLabelText(/product type/i), {
    target: { value: "service" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

  // Without this reset the backend would 422 from a tab the user can't see.
  await waitFor(() =>
    expect(updateProductTemplate).toHaveBeenCalledWith(
      "p1",
      expect.objectContaining({
        type: "service",
        is_storable: false,
        tracking: "none",
      }),
    ),
  );
});

it("sends you to the one screen that reads stock, rather than showing a figure here", () => {
  render(
    <ProductTemplateForm
      mode="edit"
      template={{ ...TEMPLATE, is_storable: true }}
    />,
  );
  openInventoryTab();

  // This used to promise the figures would appear here "once stock moves are
  // available". They are available now — the whole Inventory module shipped —
  // so the promise was stale. Printing a number here as well would give two
  // places to read stock, and they would disagree the moment one went stale.
  const link = screen.getByRole("link", { name: /physical inventory/i });
  expect(link).toHaveAttribute("href", "/inventory/physical-inventory");
});

// ── Costing method (NAP-139) ─────────────────────────────────────────────────

it("defaults the costing method to Standard Price", () => {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  openInventoryTab();

  expect(screen.getByLabelText(/costing method/i)).toHaveValue("standard");
});

it("offers the costing method whether or not inventory is tracked", () => {
  // A consumable that isn't counted still has a cost worth maintaining.
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  openInventoryTab();

  expect(screen.getByLabelText(/costing method/i)).toBeInTheDocument();
});

it("saves a switch to Average Cost", async () => {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  startEditing();
  openInventoryTab();

  fireEvent.change(screen.getByLabelText(/costing method/i), {
    target: { value: "average" },
  });
  expect(screen.getByLabelText(/costing method/i)).toHaveValue("average");

  fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

  await waitFor(() =>
    expect(updateProductTemplate).toHaveBeenCalledWith(
      "p1",
      expect.objectContaining({ cost_method: "average" }),
    ),
  );
});

it("reflects a product already on Average Cost", () => {
  render(
    <ProductTemplateForm
      mode="edit"
      template={{ ...TEMPLATE, cost_method: "average" }}
    />,
  );
  openInventoryTab();

  expect(screen.getByLabelText(/costing method/i)).toHaveValue("average");
});
