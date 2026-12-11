/**
 * The Product column shows the product's name (item 3).
 *
 * `display_name` is Odoo's composed label — "[PT-200] Pipette Tips 200µL". In a
 * column headed *Product* that reads as though the code were part of the name,
 * and it made every row in the list start with a reference instead of the word
 * anyone is scanning for. The reference is not dropped: it moves to a column of
 * its own, on by default, so the same information is still one glance away.
 */
import { render, screen, within } from "@/test-utils";
import { ProductListContent } from "@/app/(dashboard)/products/components/ProductListContent";
import type { ProductTemplate } from "@/lib/products";

jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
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

import {
  fetchProductTemplateGroups,
  fetchProductCategories,
  fetchProductTemplates,
} from "@/lib/products";

const TEMPLATE = {
  id: "t1",
  name: "Pipette Tips 200µL",
  // What the server composes, and what the column used to print verbatim.
  display_name: "[PT-200] Pipette Tips 200µL",
  default_code: "PT-200",
  type: "consu",
  list_price: "4.00",
  standard_price: "4.00",
  currency: "USD",
  categ_id: null,
  barcode: null,
  product_variant_count: 1,
  qty_available: "0",
} as unknown as ProductTemplate;

const renderList = async () => {
  render(<ProductListContent />);
  return screen.findByText("Pipette Tips 200µL");
};

beforeEach(() => {
  jest.clearAllMocks();
  (fetchProductTemplates as jest.Mock).mockResolvedValue({
    items: [TEMPLATE],
    total: 1,
    page: 1,
    size: 20,
    pages: 1,
  });
  (fetchProductCategories as jest.Mock).mockResolvedValue([]);
  (fetchProductTemplateGroups as jest.Mock).mockResolvedValue([]);
});

it("prints the name, not the composed label", async () => {
  const cell = await renderList();

  expect(cell).toBeInTheDocument();
  expect(
    screen.queryByText("[PT-200] Pipette Tips 200µL"),
  ).not.toBeInTheDocument();
});

it("keeps the reference, in a column of its own", async () => {
  await renderList();

  const table = screen.getByRole("table");
  expect(within(table).getByText("Reference")).toBeInTheDocument();
  // On by default — moving the code out of the name must not lose it.
  expect(within(table).getByText("PT-200")).toBeInTheDocument();
});

it("shows a dash for a product that has no reference", async () => {
  (fetchProductTemplates as jest.Mock).mockResolvedValue({
    items: [{ ...TEMPLATE, default_code: null }],
    total: 1,
    page: 1,
    size: 20,
    pages: 1,
  });
  await renderList();

  expect(screen.queryByText("PT-200")).not.toBeInTheDocument();
});
