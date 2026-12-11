import { render, screen, fireEvent, waitFor } from "@/test-utils";
import ProductCategoriesPage from "@/app/(dashboard)/products/config/categories/page";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/products/config/categories"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { id: "u1", is_admin: true, groups: [] }, accessToken: "t" } }),
}));
jest.mock("@/lib/products", () => ({
  fetchProductCategories: jest.fn(),
  fetchValuationDefaults: jest.fn(),
  createProductCategory: jest.fn(),
  updateProductCategory: jest.fn(),
  deleteProductCategory: jest.fn(),
}));

/* The form reads the account list from `inventory` and the resolution from
   `products`, and needs both before it can show which account a field will use.
   Mocking only one leaves the group rendering but empty — which is what the
   screen looked like before, so an under-mocked test would pass against the
   very behaviour being replaced. */
jest.mock("@/lib/inventory", () => ({
  fetchValuationAccounts: jest.fn(),
}));

import {
  fetchProductCategories,
  fetchValuationDefaults,
  createProductCategory,
  updateProductCategory,
} from "@/lib/products";
import { fetchValuationAccounts } from "@/lib/inventory";

const ACCOUNTS = [
  { id: "a-1210", code: "1210", name: "Stock Valuation", type: "asset" },
  { id: "a-1220", code: "1220", name: "Stock Interim (Received)", type: "asset" },
  { id: "a-1230", code: "1230", name: "Stock Interim (Delivered)", type: "asset" },
  { id: "a-5000", code: "5000", name: "Cost of Goods Sold", type: "expense" },
  { id: "a-5050", code: "5050", name: "Purchase Price Difference", type: "expense" },
];

/** What the chart resolves to, as the server reports it. */
const DEFAULTS = {
  stock_valuation_account_id: "a-1210",
  stock_input_account_id: "a-1220",
  stock_output_account_id: "a-1230",
  stock_expense_account_id: "a-5000",
  stock_price_difference_account_id: "a-5050",
};

beforeEach(() => {
  jest.clearAllMocks();
  (fetchProductCategories as jest.Mock).mockResolvedValue([
    { id: "p1", name: "Default", parent_id: null, complete_name: "Default", is_seed: true, product_count: 3 },
  ]);
  (fetchValuationDefaults as jest.Mock).mockResolvedValue(DEFAULTS);
  (fetchValuationAccounts as jest.Mock).mockResolvedValue(ACCOUNTS);
});

it("lists product categories", async () => {
  render(<ProductCategoriesPage />);
  expect(await screen.findByText("Default")).toBeInTheDocument();
});

it("creates a category with a parent", async () => {
  (createProductCategory as jest.Mock).mockResolvedValue({ id: "p2", name: "Reagents", parent_id: "p1", complete_name: "Default / Reagents", product_count: 0 });
  render(<ProductCategoriesPage />);
  await screen.findByText("Default");
  fireEvent.click(screen.getByRole("button", { name: /new category/i }));
  fireEvent.change(screen.getByPlaceholderText(/e\.g\. Reagents/i), { target: { value: "Reagents" } });
  fireEvent.change(screen.getByLabelText(/parent/i), { target: { value: "p1" } });
  fireEvent.click(screen.getByRole("button", { name: /create category/i }));
  // Costing method and valuation are explicit controls on the form now, so
  // they are always part of the payload — the defaults shown are the values
  // being chosen, not fields left unset.
  await waitFor(() =>
    expect(createProductCategory).toHaveBeenCalledWith({
      name: "Reagents",
      parent_id: "p1",
      cost_method: "standard",
      stock_valuation: false,
      // Explicit null, not omitted: blank means "inherit the expiry warning
      // window", which has to stay distinguishable from "leave it as it was"
      // (NAP-208).
      expiry_horizon_days: null,
    }),
  );
});

it("sends a null parent for a top-level category", async () => {
  (createProductCategory as jest.Mock).mockResolvedValue({
    id: "p3", name: "Raw Materials", parent_id: null,
    complete_name: "Raw Materials", product_count: 0,
  });
  render(<ProductCategoriesPage />);
  await screen.findByText("Default");
  fireEvent.click(screen.getByRole("button", { name: /new category/i }));
  fireEvent.change(screen.getByPlaceholderText(/e\.g\. Reagents/i), {
    target: { value: "Raw Materials" },
  });
  fireEvent.click(screen.getByRole("button", { name: /create category/i }));

  // Explicit null, not an omitted key. The server treats "under the default"
  // and "a root of its own" as different requests, and before this the default
  // reparented every attempt.
  await waitFor(() =>
    expect(createProductCategory).toHaveBeenCalledWith(
      expect.objectContaining({ parent_id: null }),
    ),
  );
});

it("keeps the stock accounts off this form entirely", async () => {
  /* They used to appear under Automated — five dropdowns, then folded behind
     an "Edit accounts" button. Neither belongs here.

     The person creating a product category is naming a family of products.
     They are not choosing a general ledger account, would mostly not
     recognise one, and a wrong pick surfaces weeks later as a receipt that
     will not validate. `_apply_category_valuation` on the server fills every
     blank from the seeded chart when valuation is turned on, which is the
     same result the form produced when the group was left alone — which was
     almost every time. */
  render(<ProductCategoriesPage />);
  await screen.findByText("Default");
  fireEvent.click(screen.getByRole("button", { name: /new category/i }));
  fireEvent.change(screen.getByLabelText(/inventory valuation/i), {
    target: { value: "automated" },
  });

  expect(screen.queryByText(/account stock properties/i)).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /edit accounts/i }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByLabelText(/stock valuation account/i),
  ).not.toBeInTheDocument();
  // The choice that does belong here is still offered.
  expect(screen.getByLabelText(/inventory valuation/i)).toHaveValue("automated");
});

it("sends no accounts, and lets the server fill them", async () => {
  /* The payload carries the decision, not its consequences. */
  (createProductCategory as jest.Mock).mockResolvedValue({
    id: "p4", name: "Valued", parent_id: null, complete_name: "Valued", product_count: 0,
  });
  render(<ProductCategoriesPage />);
  await screen.findByText("Default");
  fireEvent.click(screen.getByRole("button", { name: /new category/i }));
  fireEvent.change(screen.getByPlaceholderText(/e\.g\. Reagents/i), {
    target: { value: "Valued" },
  });
  fireEvent.change(screen.getByLabelText(/inventory valuation/i), {
    target: { value: "automated" },
  });
  fireEvent.click(screen.getByRole("button", { name: /create category/i }));

  await waitFor(() => expect(createProductCategory).toHaveBeenCalled());
  const payload = (createProductCategory as jest.Mock).mock.calls[0][0];
  expect(payload.stock_valuation).toBe(true);
  for (const key of Object.keys(payload)) {
    expect(key).not.toMatch(/_account_id$/);
  }
});


/** A category that has earned the expiry field: it holds batch-tracked stock. */
const TRACKED = {
  id: "p9",
  name: "Swabs",
  parent_id: "p1",
  complete_name: "Default / Swabs",
  product_count: 1,
  expiry_horizon_days: null,
  effective_expiry_horizon_days: 30,
  has_tracked_products: true,
};

const withTracked = (over: Record<string, unknown> = {}) => {
  (fetchProductCategories as jest.Mock).mockResolvedValue([
    {
      id: "p1",
      name: "Default",
      parent_id: null,
      complete_name: "Default",
      is_seed: true,
      product_count: 3,
    },
    { ...TRACKED, ...over },
  ]);
};

/** Open the second row's Edit modal. */
const editTracked = async () => {
  render(<ProductCategoriesPage />);
  await screen.findByText("Default / Swabs");
  fireEvent.click(screen.getAllByRole("button", { name: /edit/i })[1]);
};

it("sends the expiry window a category names", async () => {
  withTracked();
  (updateProductCategory as jest.Mock).mockResolvedValue({ ...TRACKED });
  await editTracked();

  fireEvent.change(await screen.findByLabelText(/expiry warning/i), {
    target: { value: "180" },
  });
  fireEvent.click(screen.getByRole("button", { name: /save changes/i }));

  await waitFor(() =>
    expect(updateProductCategory).toHaveBeenCalledWith(
      "p9",
      expect.objectContaining({ expiry_horizon_days: 180 }),
    ),
  );
});

it("keeps the expiry window off a form that has nothing to warn about", async () => {
  /* Only a product tracked by batch or serial can carry an expiry date, so on
     a category holding none this is a field answering a question nobody in it
     can ask. A brand-new category holds nothing at all. */
  render(<ProductCategoriesPage />);
  await screen.findByText("Default");
  fireEvent.click(screen.getByRole("button", { name: /new category/i }));

  expect(screen.queryByLabelText(/expiry warning/i)).not.toBeInTheDocument();
  // The rest of the form is untouched.
  expect(screen.getByLabelText(/inventory valuation/i)).toBeInTheDocument();
});

it("offers it once the category holds batch-tracked stock", async () => {
  withTracked();
  await editTracked();

  expect(await screen.findByLabelText(/expiry warning/i)).toBeInTheDocument();
});

it("never hides a window somebody already set", async () => {
  /* Otherwise removing the last tracked product from a category would make a
     live setting invisible — still in force, with no way to see or clear it. */
  withTracked({ has_tracked_products: false, expiry_horizon_days: 90 });
  await editTracked();

  expect(await screen.findByLabelText(/expiry warning/i)).toHaveValue(90);
});

it("says what a blank window will actually resolve to", async () => {
  /* The same lesson the valuation accounts learned: a rule described but not
     resolved is a rule nobody can check before saving. "Inherits" alone does
     not tell you whether that means 30 or 180. */
  (fetchProductCategories as jest.Mock).mockResolvedValue([
    {
      id: "p1",
      name: "Default",
      parent_id: null,
      complete_name: "Default",
      is_seed: true,
      product_count: 3,
    },
    {
      id: "p9",
      name: "Swabs",
      parent_id: "p1",
      complete_name: "Default / Swabs",
      product_count: 1,
      expiry_horizon_days: null,
      effective_expiry_horizon_days: 180,
      has_tracked_products: true,
    },
  ]);
  render(<ProductCategoriesPage />);
  await screen.findByText("Default / Swabs");

  fireEvent.click(screen.getAllByRole("button", { name: /edit/i })[1]);

  expect(
    await screen.findByText(/currently 180 days/i),
  ).toBeInTheDocument();
});

it("refuses a window that is not a whole number of days", async () => {
  withTracked();
  await editTracked();

  fireEvent.change(await screen.findByLabelText(/expiry warning/i), {
    target: { value: "9999" },
  });
  fireEvent.click(screen.getByRole("button", { name: /save changes/i }));

  expect(
    await screen.findByText(/whole number of days, 0 to 3650/i),
  ).toBeInTheDocument();
  expect(updateProductCategory).not.toHaveBeenCalled();
});
