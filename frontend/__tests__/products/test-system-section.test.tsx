import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { ProductTemplateForm } from "@/app/(dashboard)/products/components/ProductTemplateForm";
import type { ProductTemplate } from "@/lib/products";

/**
 * The Test System section is hidden.
 *
 * The column, the API and the purchase-line intake action all still exist and
 * are tested elsewhere; `SHOW_TEST_SYSTEM_SECTION` in ProductTemplateForm only
 * decides whether the form asks the question. Buying live animals through
 * Products is not something this company does yet, and a section nobody uses
 * is a section that gets ticked by mistake.
 *
 * The second test is the one that matters. Hiding an input is the easy half;
 * the classic way to get it wrong is to hide the field and then drop its value
 * on the next save, so a product somebody flagged through the API quietly
 * un-flags itself the first time anyone edits its name.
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

import { updateProductTemplate } from "@/lib/products";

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

/** A product somebody flagged before the section was hidden, or through the API. */
const FLAGGED = {
  ...BASE,
  name: "Beagle Dog, male",
  is_test_system: true,
  species_id: "sp1",
  sex: "male",
} as unknown as ProductTemplate;

beforeEach(() => jest.clearAllMocks());

it("does not offer the Test System section on a new product", () => {
  render(<ProductTemplateForm mode="create" />);
  expect(screen.queryByText("Test System")).not.toBeInTheDocument();
  expect(screen.queryByText(/Is a test system/i)).not.toBeInTheDocument();
  expect(
    screen.queryByText(/This product is a live animal/i),
  ).not.toBeInTheDocument();
});

it("does not offer it when editing either", () => {
  render(<ProductTemplateForm mode="edit" template={BASE} />);
  fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
  expect(screen.queryByText("Test System")).not.toBeInTheDocument();
  expect(screen.queryByLabelText(/species/i)).not.toBeInTheDocument();
});

it("never fetches the species catalogue while it is hidden", () => {
  render(<ProductTemplateForm mode="edit" template={FLAGGED} />);
  expect(getSpeciesList).not.toHaveBeenCalled();
});

it("keeps an already-flagged product flagged through an ordinary edit", async () => {
  // The failure this guards: hide the input, and the next save writes the
  // draft without it — silently unflagging a product that a purchase order
  // line depends on.
  render(<ProductTemplateForm mode="edit" template={FLAGGED} />);
  fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
  fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

  await waitFor(() => expect(updateProductTemplate).toHaveBeenCalled());
  const [, payload] = (updateProductTemplate as jest.Mock).mock.calls[0];
  expect(payload.is_test_system).toBe(true);
  expect(payload.species_id).toBe("sp1");
  expect(payload.sex).toBe("male");
});
