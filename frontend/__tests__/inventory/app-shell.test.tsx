import { render, screen, waitFor } from "@/test-utils";
import InventoryPage from "@/app/(dashboard)/inventory/page";
import { INVENTORY_NAV, type NavGroupChild } from "@/lib/nav-configs";

const mockReplace = jest.fn();
// Shared instance so a test can request a tab before rendering; reset per test.
const mockSearchParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/inventory"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: mockReplace })),
  useSearchParams: () => mockSearchParams,
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchStockQuantSummary: jest.fn(() =>
      Promise.resolve({ rows: 0, quantity: "0", reserved_quantity: "0", available_quantity: "0" }),
    ),
    fetchStockLocationPage: jest.fn(() =>
      Promise.resolve({ items: [], total: 0, page: 1, size: 1, pages: 1 }),
    ),
    fetchStockLocations: jest.fn(() => Promise.resolve([])),
    fetchTransferPage: jest.fn(() =>
      Promise.resolve({ items: [], total: 0, page: 1, size: 1, pages: 1 }),
    ),
    // Overview operation-type cards (NAP-157) and the sidebar's storage-location
    // flag lookup (NAP-155) — both stubbed so this file stays about shell gating.
    fetchOperationTypeOverview: jest.fn(() => Promise.resolve([])),
    getInventorySettings: jest.fn(() =>
      Promise.resolve({ id: "s1", storage_locations: true }),
    ),
  };
});

// The Products tab pulls in the whole catalogue component; stub it so this file
// tests the shell's gating, not the product list.
const productListSpy = jest.fn();
jest.mock("@/app/(dashboard)/products/components/ProductListContent", () => ({
  ProductListContent: () => {
    productListSpy();
    return <div data-testid="product-list" />;
  },
}));

const withGroups = (groups: { app_name: string; permissions: string[] }[]) => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: false, groups },
    accessToken: "t",
  },
});

const INVENTORY_ONLY = withGroups([
  { app_name: "inventory", permissions: ["read", "create", "update"] },
]);
const BOTH = withGroups([
  { app_name: "inventory", permissions: ["read", "create", "update"] },
  { app_name: "products", permissions: ["read"] },
]);
/** Holds neither app, so there is no products read right to inherit from
 *  anywhere — the only remaining shape with no Products tab. */
const NO_READ_ANYWHERE = withGroups([
  { app_name: "sop_documents", permissions: ["read"] },
]);

beforeEach(() => {
  jest.clearAllMocks();
  mockSearchParams.delete("tab");
  mockUseAuth.mockReturnValue(BOTH);
});

// ── The shell's landing page ──────────────────────────────────────────────────

it("lands on the overview, not the catalogue, with no tab requested", async () => {
  // Bare `/inventory` is where the sidebar's "Overview" entry points, so that
  // is what it has to show — for anyone, product rights or not.
  render(<InventoryPage />);
  await waitFor(() => expect(screen.getByText("On Hand")).toBeInTheDocument());

  expect(productListSpy).not.toHaveBeenCalled();
  expect(screen.queryByTestId("product-list")).not.toBeInTheDocument();
});

it("gives an inventory-only user the Products tab", async () => {
  // An `inventory` grant now answers for `products: read`, so the catalogue is
  // theirs to open — the cross-app 403 NAP-136 forbids is gone because the
  // right is genuinely held, not because the tab is hidden.
  mockUseAuth.mockReturnValue(INVENTORY_ONLY);

  render(<InventoryPage />);
  await waitFor(() => expect(screen.getByText("On Hand")).toBeInTheDocument());

  expect(screen.getByRole("tab", { name: /^products$/i })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: /^overview$/i })).toBeInTheDocument();
});

it("hides the Products tab for someone holding neither app's read right", async () => {
  mockUseAuth.mockReturnValue(NO_READ_ANYWHERE);

  render(<InventoryPage />);
  await waitFor(() => expect(screen.getByText("On Hand")).toBeInTheDocument());

  expect(screen.queryByRole("tab", { name: /^products$/i })).not.toBeInTheDocument();
  // With only one tab there is no tab bar to show at all.
  expect(screen.queryByRole("tab", { name: /^overview$/i })).not.toBeInTheDocument();
  expect(productListSpy).not.toHaveBeenCalled();
});

it("shows the catalogue when it is the requested tab", async () => {
  mockSearchParams.set("tab", "products");

  render(<InventoryPage />);

  expect(await screen.findByTestId("product-list")).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: /^products$/i })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: /^overview$/i })).toBeInTheDocument();
});

it("leads the overview with the numbers that matter", async () => {
  mockUseAuth.mockReturnValue(INVENTORY_ONLY);

  render(<InventoryPage />);
  await waitFor(() => expect(screen.getByText("On Hand")).toBeInTheDocument());

  expect(screen.getByText("To Receive")).toBeInTheDocument();
  expect(screen.getByText("To Deliver")).toBeInTheDocument();
  expect(screen.getByText("Shelves")).toBeInTheDocument();
});

// ── The nav ───────────────────────────────────────────────────────────────────

type FlatEntry = { label: string; appId?: string; perms?: string[] };

// Recurses, resolving appId/permissions down the chain the same way AppSidebar
// does: a child without its own inherits its nearest ancestor's. Only leaves
// come back — group labels are structure, not screens.
const flattenChildren = (
  children: NavGroupChild[],
  appId?: string,
  perms?: string[],
): FlatEntry[] =>
  children.flatMap((c) =>
    c.type === "group"
      ? flattenChildren(c.children, c.appId ?? appId, c.requiredPermissions ?? perms)
      : [
          {
            label: c.label,
            appId: c.appId ?? appId,
            perms: c.requiredPermissions ?? perms,
          },
        ],
  );

const flatten = (nav: typeof INVENTORY_NAV.nav): FlatEntry[] =>
  nav.flatMap((e) =>
    e.type === "group"
      ? flattenChildren(e.children, e.appId, e.requiredPermissions)
      : [{ label: e.label, appId: e.appId, perms: e.requiredPermissions }],
  );

// The on-hand screen is "Physical Inventory" — what it shows is the count of
// what is physically on each shelf, and adjusting is one thing you can do from
// it rather than its purpose.
//
// "Settings" left this list with NAP-216: the screen is gone, because the UoM
// toggle was all it held and that now lives on the screen it governs. "UoM"
// takes its place as the configuration leaf inside Warehouse Management.
const STOCK_SCREENS = [
  "Receipts",
  "Deliveries",
  "Physical Inventory",
  "Shelves",
  "UoM",
];

it("hosts all five stock screens", () => {
  const labels = flatten(INVENTORY_NAV.nav).map((e) => e.label);
  for (const screenName of STOCK_SCREENS) {
    expect(labels).toContain(screenName);
  }
});

it("gates every stock screen on the inventory app, never on products", () => {
  const stock = flatten(INVENTORY_NAV.nav).filter((e) =>
    STOCK_SCREENS.includes(e.label),
  );
  expect(stock).toHaveLength(5);
  for (const entry of stock) {
    expect(entry.appId).toBe("inventory");
  }
});

it("keeps warehouse configuration behind the configure permission", () => {
  const config = flatten(INVENTORY_NAV.nav).filter((e) =>
    ["Shelves", "UoM"].includes(e.label),
  );
  expect(config).toHaveLength(2);
  for (const entry of config) {
    expect(entry.perms).toContain("configure");
  }
});

it("leaves the read-only stock screens on plain read", () => {
  const operations = flatten(INVENTORY_NAV.nav).filter((e) =>
    ["Receipts", "Deliveries", "Physical Inventory"].includes(e.label),
  );
  expect(operations).toHaveLength(3);
  for (const entry of operations) {
    expect(entry.perms).toEqual(["read"]);
  }
});

it("leaves Products on its own app, untouched", () => {
  const products = flatten(INVENTORY_NAV.nav).find((e) => e.label === "Products");
  expect(products?.appId).toBe("products");
});
