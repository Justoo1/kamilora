import { render, screen, fireEvent, within } from "@/test-utils";
import { ProductListContent } from "@/app/(dashboard)/products/components/ProductListContent";

/**
 * Group by, without loading the catalogue.
 *
 * Grouping used to fetch every product — every page of it — to sort them into
 * buckets in the browser. Now the server counts the headings, and a heading's
 * products are asked for only when it is opened, a page at a time, narrowed by
 * the same key that counted it.
 */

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
  fetchProductCategories,
  fetchProductTemplateGroups,
  fetchProductTemplates,
} from "@/lib/products";

const product = (id: string, name: string) => ({
  id,
  name,
  type: "consu",
  categ_id: "c-reagents",
  default_code: null,
  list_price: "10",
  currency: "USD",
  product_variant_count: 1,
  qty_available: "0",
  virtual_available: "0",
  uom_name: "Units",
  active: true,
});

const page = (items: unknown[], over: Record<string, unknown> = {}) => ({
  items,
  total: items.length,
  page: 1,
  size: 25,
  pages: 1,
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  (fetchProductTemplates as jest.Mock).mockResolvedValue(page([]));
  (fetchProductCategories as jest.Mock).mockResolvedValue([]);
  (fetchProductTemplateGroups as jest.Mock).mockResolvedValue([
    { key: "c-glass", label: "Glassware", count: 2 },
    { key: "c-reagents", label: "Reagents", count: 60 },
    { key: "none", label: "Uncategorized", count: 1 },
  ]);
});

async function groupByCategory() {
  render(<ProductListContent />);
  await screen.findByRole("button", { name: /group by/i });
  fireEvent.keyDown(screen.getByRole("button", { name: /group by/i }), {
    key: "Enter",
  });
  fireEvent.click(await screen.findByRole("menuitem", { name: /product category/i }));
  await screen.findByRole("button", { name: /reagents/i });
}

/** Calls that asked for one heading's products. */
const sectionCalls = () =>
  (fetchProductTemplates as jest.Mock).mock.calls
    .map(([p]) => p)
    .filter((p) => p.group_key !== undefined);

it("asks the server for the headings and their counts, not the products", async () => {
  await groupByCategory();

  expect(fetchProductTemplateGroups).toHaveBeenLastCalledWith(
    expect.objectContaining({ by: "category" }),
  );
  expect(screen.getByRole("button", { name: /glassware \(2\)/i })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /reagents \(60\)/i })).toBeInTheDocument();
  // Closed headings cost nothing but their count.
  expect(sectionCalls()).toEqual([]);
});

it("opens a heading onto its own products, by the key that counted them", async () => {
  (fetchProductTemplates as jest.Mock).mockImplementation(async (p) =>
    p.group_key === "c-glass"
      ? page([product("p1", "Beaker 50 mL"), product("p2", "Beaker 100 mL")])
      : page([]),
  );
  await groupByCategory();

  fireEvent.click(screen.getByRole("button", { name: /glassware/i }));

  expect(await screen.findByText("Beaker 50 mL")).toBeInTheDocument();
  expect(sectionCalls().at(-1)).toEqual(
    expect.objectContaining({
      group_by: "category",
      group_key: "c-glass",
      page: 1,
      size: 25,
    }),
  );
  expect(
    screen.getByRole("button", { name: /glassware/i }),
  ).toHaveAttribute("aria-expanded", "true");
});

it("pages a large heading in place", async () => {
  (fetchProductTemplates as jest.Mock).mockImplementation(async (p) =>
    p.group_key === "c-reagents"
      ? page([product(`r${p.page}`, `Reagent page ${p.page}`)], {
          total: 60,
          pages: 3,
          page: p.page,
        })
      : page([]),
  );
  await groupByCategory();

  fireEvent.click(screen.getByRole("button", { name: /reagents/i }));
  await screen.findByText("Reagent page 1");
  const row = screen.getByText("1–25 of 60").closest("tr") as HTMLElement;

  fireEvent.click(within(row).getByRole("button", { name: "Next page" }));

  expect(await screen.findByText("Reagent page 2")).toBeInTheDocument();
  expect(sectionCalls().at(-1)).toEqual(
    expect.objectContaining({ group_key: "c-reagents", page: 2 }),
  );
});

it("shows no pager on a heading that fits on one page", async () => {
  (fetchProductTemplates as jest.Mock).mockImplementation(async (p) =>
    p.group_key === "c-glass"
      ? page([product("p1", "Beaker 50 mL"), product("p2", "Beaker 100 mL")])
      : page([]),
  );
  await groupByCategory();

  fireEvent.click(screen.getByRole("button", { name: /glassware/i }));
  await screen.findByText("Beaker 50 mL");

  expect(screen.queryByRole("button", { name: "Next page" })).not.toBeInTheDocument();
});
