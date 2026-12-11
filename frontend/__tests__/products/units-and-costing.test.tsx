/**
 * Units of Measure moved, and the costing method stopped being a free choice.
 *
 * Three changes to the same part of the product form, so they share a file:
 *
 * * **Units live on the Inventory tab.** They were filed under "Units & Codes"
 *   on General, next to the barcode, which put the unit everything is counted
 *   in on a different tab from the counting.
 * * **The dropdowns name the unit.** They used to read "(default)" and "(same
 *   as UoM)" — placeholders describing a rule instead of showing its result, so
 *   the form could not answer "what unit is this product in?".
 * * **The costing method is inherited.** The category seeds it at creation, the
 *   way Odoo's `property_cost_method` does, and the form says where the value
 *   came from — otherwise nobody learns to set it once on the category.
 */
import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { ProductTemplateForm } from "@/app/(dashboard)/products/components/ProductTemplateForm";
import type { ProductCategory, ProductTemplate, UoM } from "@/lib/products";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/products/new"),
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

const UOMS = [
  /* `is_seed` + the name "Units" is exactly how the server picks its default
     (`_default_uom`); the form has to resolve it the same way or it would show
     a unit the product will not be created in.

     Deliberately NOT first in the list. A select whose value matches no option
     falls back to the first one, so with "Units" leading, every assertion below
     would pass on that fallback and prove nothing about the resolution. */
  { id: "u2", name: "Boxes", is_seed: false },
  { id: "u1", name: "Units", is_seed: true },
] as unknown as UoM[];

const CATEGORIES = [
  { id: "c1", name: "Consumables", complete_name: "All / Consumables", cost_method: "standard" },
  { id: "c2", name: "Reagents", complete_name: "All / Reagents", cost_method: "average" },
] as unknown as ProductCategory[];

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

import {
  createProductTemplate,
  fetchProductCategories,
  fetchUoMs,
} from "@/lib/products";

const TEMPLATE = {
  id: "p1",
  name: "Varnish",
  display_name: "Varnish",
  type: "consu",
  is_storable: true,
  tracking: "none",
  cost_method: "standard",
  list_price: "10.00",
  lst_price: "10.00",
  sequence: 1,
  description: null,
  uom_id: "u1",
  uom_po_id: "u1",
  categ_id: "c1",
  sale_ok: true,
  purchase_ok: true,
  active: true,
  currency: "USD",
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

const openTab = (name: RegExp) =>
  fireEvent.click(screen.getByRole("tab", { name }));

/* Both selects render before their query resolves, so the label alone is not
   enough to wait on — an empty select has value "" and every assertion below
   would read that instead of the resolved default. Wait for the options. */
const findLoadedSelect = async (label: RegExp, atLeast: number) => {
  const select = (await screen.findByLabelText(label)) as HTMLSelectElement;
  await waitFor(() => expect(select.options.length).toBeGreaterThanOrEqual(atLeast));
  return select;
};

const findUnitSelect = () => findLoadedSelect(/^unit of measure$/i, 2);
/* Two, not three. The select used to open with a synthetic "(default: All)"
   row on top of the real categories; it now lists only what exists. */
const findCategorySelect = () => findLoadedSelect(/^category$/i, 2);

beforeEach(() => {
  jest.clearAllMocks();
  (fetchUoMs as jest.Mock).mockResolvedValue({ items: UOMS });
  (fetchProductCategories as jest.Mock).mockResolvedValue(CATEGORIES);
});

// ── Units moved ─────────────────────────────────────────────────────────────

it("no longer keeps the unit on the General tab", async () => {
  render(<ProductTemplateForm mode="create" />);

  // General is the tab that opens, so this is the state the operator lands in.
  expect(
    screen.queryByLabelText(/^unit of measure$/i),
  ).not.toBeInTheDocument();
  expect(screen.queryByText("Units & Codes")).not.toBeInTheDocument();
});

it("puts the unit on the Inventory tab, where the counting is", async () => {
  render(<ProductTemplateForm mode="create" />);
  openTab(/^inventory$/i);

  expect(await findUnitSelect()).toBeInTheDocument();
  expect(screen.getByLabelText(/purchase uom/i)).toBeInTheDocument();
});

it("still offers a unit for a service, which has no stock but is sold by one", () => {
  render(
    <ProductTemplateForm
      mode="edit"
      template={{ ...TEMPLATE, type: "service" } as ProductTemplate}
    />,
  );
  openTab(/^inventory$/i);

  // The service branch replaces the stock options — it must not swallow the
  // unit with them.
  expect(screen.getByText(/A service has nothing to stock/i)).toBeInTheDocument();
  expect(screen.getByLabelText(/^unit of measure$/i)).toBeInTheDocument();
  expect(screen.queryByText("Track Inventory")).not.toBeInTheDocument();
});

// ── The dropdowns name the unit ─────────────────────────────────────────────

it("shows the seeded default by name instead of the word (default)", async () => {
  render(<ProductTemplateForm mode="create" />);
  openTab(/^inventory$/i);

  const select = await findUnitSelect();
  expect(select.value).toBe("u1");
  expect(screen.queryByText("(default)")).not.toBeInTheDocument();
});

it("shows the purchase unit as the stocking unit, not (same as UoM)", async () => {
  render(<ProductTemplateForm mode="create" />);
  openTab(/^inventory$/i);
  await findUnitSelect();

  const po = screen.getByLabelText(/purchase uom/i) as HTMLSelectElement;
  expect(po.value).toBe("u1");
  expect(screen.queryByText("(same as UoM)")).not.toBeInTheDocument();
});

it("follows the stocking unit until the purchase unit is set apart", async () => {
  render(<ProductTemplateForm mode="create" />);
  openTab(/^inventory$/i);

  fireEvent.change(await findUnitSelect(), { target: { value: "u2" } });

  const po = screen.getByLabelText(/purchase uom/i) as HTMLSelectElement;
  expect(po.value).toBe("u2");
});

it("prices the cost against the unit even though it now lives elsewhere", async () => {
  render(<ProductTemplateForm mode="create" />);
  openTab(/^inventory$/i);
  fireEvent.change(await findUnitSelect(), { target: { value: "u2" } });
  openTab(/^general information$/i);

  expect(screen.getByLabelText(/cost \(per Boxes\)/i)).toBeInTheDocument();
});

// ── Costing method is inherited ─────────────────────────────────────────────

const costingSelect = () =>
  screen.getByLabelText(/costing method/i) as HTMLSelectElement;

it("takes the costing method from the category picked on a new product", async () => {
  render(<ProductTemplateForm mode="create" />);
  await findCategorySelect();

  fireEvent.change(screen.getByLabelText(/^category$/i), {
    target: { value: "c2" },
  });
  openTab(/^inventory$/i);

  expect(costingSelect().value).toBe("average");
  expect(screen.getByText(/inherited from All \/ Reagents/i)).toBeInTheDocument();
});

it("says which category a differing costing method is overriding", async () => {
  render(<ProductTemplateForm mode="create" />);
  await findCategorySelect();

  fireEvent.change(screen.getByLabelText(/^category$/i), {
    target: { value: "c2" },
  });
  openTab(/^inventory$/i);
  fireEvent.change(costingSelect(), { target: { value: "standard" } });

  // Scoped to the caption: the same wording is also one of the options, and
  // naming the method the category uses is the whole point of the sentence.
  expect(screen.getByText(/overrides All \/ Reagents/i)).toHaveTextContent(
    "Average Cost (AVCO)",
  );
});

it("stops inheriting once the operator has chosen for themselves", async () => {
  render(<ProductTemplateForm mode="create" />);
  await findCategorySelect();

  openTab(/^inventory$/i);
  fireEvent.change(costingSelect(), { target: { value: "average" } });

  openTab(/^general information$/i);
  fireEvent.change(screen.getByLabelText(/^category$/i), {
    target: { value: "c1" },
  });
  openTab(/^inventory$/i);

  // c1 is standard. A deliberate choice is not a default to be overwritten.
  expect(costingSelect().value).toBe("average");
});

it("does not re-cost an existing product when its category changes", async () => {
  // The server does not either: re-costing everything in a category is a stock
  // revaluation, not a settings edit.
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
  await findCategorySelect();

  fireEvent.change(screen.getByLabelText(/^category$/i), {
    target: { value: "c2" },
  });
  openTab(/^inventory$/i);

  expect(costingSelect().value).toBe("standard");
  expect(screen.getByText(/overrides All \/ Reagents/i)).toBeInTheDocument();
});

/* ── The category dropdown offers each category once ─────────────────────────
 *
 * It used to render a hardcoded "(default: All)" row above the fetched list.
 * Sending no category makes the server fall back to the seeded "Default" root, so
 * that row and the real "All" beneath it were the same choice written twice —
 * and on a fresh tenant, which has exactly one category, the dropdown offered
 * two identical answers to a question with one.
 */

const SEEDED = [
  {
    id: "root",
    name: "All",
    complete_name: "All",
    parent_id: null,
    is_seed: true,
    cost_method: "average",
  },
] as unknown as ProductCategory[];

it("offers one option per category, and no synthetic extra", async () => {
  (fetchProductCategories as jest.Mock).mockResolvedValue(SEEDED);
  render(<ProductTemplateForm mode="create" />);

  const select = await findLoadedSelect(/^category$/i, 1);

  expect(select.options).toHaveLength(1);
  expect(select.options[0].textContent).toBe("All");
});

it("saves the category it is showing, untouched", async () => {
  /* Asserted on the payload, not on `select.value`. A <select> whose value
     matches no option displays the FIRST one, so with a single-category
     fixture the DOM reads "root" whether or not anything preselected it —
     the assertion would pass with the feature removed. What cannot be faked
     is what gets sent. */
  (fetchProductCategories as jest.Mock).mockResolvedValue(SEEDED);
  (createProductTemplate as jest.Mock).mockResolvedValue({ id: "new" });
  render(<ProductTemplateForm mode="create" />);
  await findLoadedSelect(/^category$/i, 1);

  fireEvent.change(screen.getByLabelText(/product name/i), {
    target: { value: "Reagent B" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

  await waitFor(() => expect(createProductTemplate).toHaveBeenCalled());
  expect((createProductTemplate as jest.Mock).mock.calls[0][0]).toEqual(
    expect.objectContaining({ categ_id: "root", cost_method: "average" }),
  );
});

it("inherits the default category's costing method too", async () => {
  (fetchProductCategories as jest.Mock).mockResolvedValue(SEEDED);
  render(<ProductTemplateForm mode="create" />);
  await findLoadedSelect(/^category$/i, 1);

  openTab(/^inventory$/i);

  /* The form always sends a costing method, so the server's own fallback never
     fires from here. Without inheriting on the preselect, a product created
     without opening the dropdown would sit on "standard" while its category
     said Average. */
  await waitFor(() => expect(costingSelect().value).toBe("average"));
});

it("picks the seeded root, not merely the first row", async () => {
  /* Ordering is the server's, not ours — the root is identified the way
     `_default_category` identifies it: seeded, with no parent. */
  (fetchProductCategories as jest.Mock).mockResolvedValue([
    {
      id: "child",
      name: "Reagents",
      complete_name: "All / Reagents",
      parent_id: "root",
      is_seed: false,
      cost_method: "fifo",
    },
    ...SEEDED,
  ] as unknown as ProductCategory[]);
  render(<ProductTemplateForm mode="create" />);

  const select = await findLoadedSelect(/^category$/i, 2);

  await waitFor(() => expect(select.value).toBe("root"));
});

it("leaves an existing product on the category it was saved with", async () => {
  (fetchProductCategories as jest.Mock).mockResolvedValue(SEEDED);
  /* TEMPLATE carries categ_id "c1", which is not even in this list. Editing
     must not quietly move a product to the default. */
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);

  const select = await screen.findByLabelText(/^category$/i);

  await waitFor(() =>
    expect(fetchProductCategories as jest.Mock).toHaveBeenCalled(),
  );
  expect((select as HTMLSelectElement).value).not.toBe("root");
});
