/**
 * Deleting a product that has history.
 *
 * The API refuses a hard delete once a product has been received, sent,
 * ordered or invoiced — that history has to stay readable. The refusal used to
 * be a bare "referenced elsewhere" toast. Now the dialog says what is holding
 * the product and offers Archive, the one thing that works, right there.
 */
import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { ProductTemplateForm } from "@/app/(dashboard)/products/components/ProductTemplateForm";
import { ApiError } from "@/lib/api-client";
import type { ProductTemplate } from "@/lib/products";

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/products/p1"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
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
    deleteProductTemplate: jest.fn(),
    archiveProductTemplate: jest.fn(),
  };
});

jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: () => null,
}));

import { archiveProductTemplate, deleteProductTemplate } from "@/lib/products";

const TEMPLATE = {
  id: "p1",
  name: "Tris Buffer",
  display_name: "Tris Buffer",
  type: "consu",
  is_storable: true,
  tracking: "lot",
  list_price: "0",
  lst_price: "0",
  sequence: 1,
  uom_id: "u1",
  uom_po_id: "u1",
  categ_id: null,
  sale_ok: true,
  purchase_ok: true,
  active: true,
  currency: "USD",
  taxes: [],
  product_variant_count: 1,
  default_code: null,
  barcode: null,
  standard_price: "12.50",
  volume: 0,
  weight: 0,
  pricelist_item_count: 0,
  qty_available: "0",
  incoming_qty: "0",
  outgoing_qty: "0",
  virtual_available: "0",
} as unknown as ProductTemplate;

const REFUSAL =
  "Tris Buffer can't be deleted: it appears on 18 stock movements, and deleting it " +
  "would break that history. Archive it instead — it disappears from lists and " +
  "pickers, and its history stays.";

async function pressDelete() {
  fireEvent.keyDown(screen.getByRole("button", { name: /actions/i }), { key: "Enter" });
  fireEvent.click(await screen.findByRole("menuitem", { name: /delete/i }));
  fireEvent.click(await screen.findByRole("button", { name: /^delete$/i }));
}

beforeEach(() => jest.clearAllMocks());

it("explains a refused delete and offers Archive instead", async () => {
  (deleteProductTemplate as jest.Mock).mockRejectedValue(
    new ApiError(REFUSAL, 409, "product_referenced", {
      references: [{ what: "stock movements", count: 18 }],
    }),
  );
  (archiveProductTemplate as jest.Mock).mockResolvedValue(undefined);
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);

  await pressDelete();

  expect(await screen.findByText("This product has history")).toBeInTheDocument();
  expect(screen.getByText(REFUSAL)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /archive instead/i }));
  await waitFor(() => expect(archiveProductTemplate).toHaveBeenCalledWith("p1"));
  await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/products"));
});

it("does not offer Archive for a product that is already archived", async () => {
  (deleteProductTemplate as jest.Mock).mockRejectedValue(
    new ApiError(REFUSAL, 409, "product_referenced"),
  );
  render(
    <ProductTemplateForm
      mode="edit"
      template={{ ...TEMPLATE, active: false } as ProductTemplate}
    />,
  );

  await pressDelete();

  expect(await screen.findByText(/already archived/i)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /archive instead/i })).not.toBeInTheDocument();
});

it("closes the dialog on any other failure, as before", async () => {
  (deleteProductTemplate as jest.Mock).mockRejectedValue(
    new ApiError("Something else went wrong", 500),
  );
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);

  await pressDelete();

  await waitFor(() =>
    expect(screen.queryByRole("button", { name: /^delete$/i })).not.toBeInTheDocument(),
  );
  expect(screen.queryByText("This product has history")).not.toBeInTheDocument();
  expect(await screen.findByText("Something else went wrong")).toBeInTheDocument();
});
