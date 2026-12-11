import { render, screen, fireEvent } from "@/test-utils";
import { ProductTemplateForm } from "@/app/(dashboard)/products/components/ProductTemplateForm";
import type { ProductTemplate } from "@/lib/products";

/**
 * Track By no longer offers serial (NAP-214).
 *
 * Nothing this lab stocks is tracked one unit at a time, and a mode that
 * forces a line per unit is an expensive mistake to make by accident on a box
 * of pipette tips.
 *
 * The second test is the one that matters. A <select> whose value matches no
 * option renders the FIRST one, so removing the option outright would display
 * a serial-tracked product as "By Quantity" and rewrite its tracking on the
 * next save — silent data loss, not a visible failure. The option stays
 * exactly where it is already true.
 */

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
    updateProductTemplate: jest.fn(() => Promise.resolve({ id: "p1" })),
    deleteProductTemplate: jest.fn(),
    archiveProductTemplate: jest.fn(),
  };
});

jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: () => null,
}));

// If the section ever renders, it fetches species. Asserting this is never
// called is a second, independent way of catching a section that came back.
const getSpeciesList = jest.fn(() => Promise.resolve([]));
jest.mock("@/lib/hr", () => ({ getSpeciesList: () => getSpeciesList() }));


const BASE = {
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
  is_test_system: false,
  species_id: null,
  sex: null,
} as unknown as ProductTemplate;

/** A storable product on the default tracking, which is where Track By
 *  actually appears — the field is hidden outright on a non-storable one. */
const STORABLE = {
  ...BASE,
  is_storable: true,
  tracking: "none" as const,
} as unknown as ProductTemplate;

it("offers only quantity and batches on a storable product", () => {
  render(<ProductTemplateForm mode="edit" template={STORABLE} />);
  fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
  fireEvent.click(screen.getByRole("tab", { name: "Inventory" }));

  // The two that remain — the control, so this cannot pass against a select
  // that rendered no options at all.
  expect(screen.getByRole("option", { name: "By Quantity" })).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "By Batches" })).toBeInTheDocument();

  expect(
    screen.queryByRole("option", { name: /unique serial number/i }),
  ).not.toBeInTheDocument();
});

it("keeps serial on a product already tracked that way", () => {
  /* Reverting the `draft.tracking === "serial"` guard in ProductTemplateForm
     makes this fail. In the real app that failure is silent: the select falls
     back to its first option and the next save rewrites tracking to "none". */
  render(
    <ProductTemplateForm
      mode="edit"
      template={{ ...STORABLE, tracking: "serial" as const }}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
  fireEvent.click(screen.getByRole("tab", { name: "Inventory" }));

  expect(
    screen.getByRole("option", { name: /unique serial number/i }),
  ).toBeInTheDocument();
});
