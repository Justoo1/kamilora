import { render, screen, fireEvent, waitFor } from "@/test-utils";
import UomConfigPage from "@/app/(dashboard)/inventory/config/uom/page";

jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/config/uom"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    getInventorySettings: jest.fn(),
    updateInventorySettings: jest.fn(),
  };
});

// The UoM toggle on this screen writes a *products* setting (NAP-156), so the
// page reads across to the products app.
jest.mock("@/lib/products", () => {
  const actual = jest.requireActual("@/lib/products");
  return {
    ...actual,
    getProductSettings: jest.fn(),
    updateProductSettings: jest.fn(),
  };
});

import { getInventorySettings, updateInventorySettings } from "@/lib/inventory";
import { getProductSettings, updateProductSettings } from "@/lib/products";

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  (getInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: true,
  });
  (getProductSettings as jest.Mock).mockResolvedValue({
    id: "p1",
    uom_enabled: true,
  });
});

// The Storage Locations toggle moved to Warehouse Management — it decides
// whether a warehouse has shelves at all, so it belongs beside the warehouses.
// Its tests moved with it, to warehouse-settings.test.tsx.

// ── The UoM toggle (NAP-156) ──────────────────────────────────────────────────
//
// It sits on this inventory screen but writes ProductSettings, so the rights
// that govern it are the products ones. Everything below is about not
// recreating the D-11/D-12 trap: a switch a user can see but not use.
//
// An `inventory` grant now carries the equivalent products right
// (`INVENTORY_EQUIVALENT` in products/dependencies.py), which is what makes that
// trap unreachable from here rather than merely unlikely: anyone who can open
// this screen can also read the flag it shows. The read/write split still holds
// — it is just answered by whichever of the two apps the user actually holds.

/** Inventory configure rights, and full products rights. */
const asInventoryAndProductManager = () => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [
        { app_name: "inventory", permissions: ["read", "create", "update", "configure"] },
        { app_name: "products", permissions: ["read", "create", "update"] },
      ],
    },
    accessToken: "t",
  },
});

/** Holds products READ and nothing else — no inventory grant to borrow an
 *  update right from, so this is the one shape that still sees a read-only
 *  toggle. */
const asProductsReaderOnly = () => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "products", permissions: ["read"] }],
    },
    accessToken: "t",
  },
});

/** Can configure inventory, can only *read* products. */
const asInventoryManagerWithReadOnlyProducts = () => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [
        { app_name: "inventory", permissions: ["read", "create", "update", "configure"] },
        { app_name: "products", permissions: ["read"] },
      ],
    },
    accessToken: "t",
  },
});

/** Can configure inventory, holds no products rights at all. */
const asInventoryOnlyManager = () => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [
        { app_name: "inventory", permissions: ["read", "create", "update", "configure"] },
      ],
    },
    accessToken: "t",
  },
});

it("renders the UoM toggle in its current state", async () => {
  (getProductSettings as jest.Mock).mockResolvedValue({
    id: "p1",
    uom_enabled: false,
  });

  render(<UomConfigPage />);
  const toggle = await screen.findByRole("switch", { name: /units of measure/i });
  expect(toggle).toHaveAttribute("aria-checked", "false");
});

it("saves the UoM toggle against the products endpoint", async () => {
  mockUseAuth.mockReturnValue(asInventoryAndProductManager());
  (updateProductSettings as jest.Mock).mockResolvedValue({
    id: "p1",
    uom_enabled: false,
  });

  render(<UomConfigPage />);
  const toggle = await screen.findByRole("switch", { name: /units of measure/i });
  fireEvent.click(toggle);

  await waitFor(() =>
    expect(updateProductSettings).toHaveBeenCalledWith({ uom_enabled: false }),
  );
  // The inventory settings endpoint must not be dragged into it.
  expect(updateInventorySettings).not.toHaveBeenCalled();
});

it("rolls the UoM toggle back when the save fails", async () => {
  (updateProductSettings as jest.Mock).mockRejectedValue(new Error("Forbidden"));

  render(<UomConfigPage />);
  const toggle = await screen.findByRole("switch", { name: /units of measure/i });
  fireEvent.click(toggle);

  expect(await screen.findByText(/forbidden/i)).toBeInTheDocument();
  await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
});

it("disables the UoM toggle for a products reader with nothing to borrow from", async () => {
  mockUseAuth.mockReturnValue(asProductsReaderOnly());

  render(<UomConfigPage />);
  const toggle = await screen.findByRole("switch", { name: /units of measure/i });

  expect(toggle).toBeDisabled();
  expect(screen.getByText(/need product edit rights/i)).toBeInTheDocument();
});

it("lets an inventory manager work the UoM toggle with no products grant", async () => {
  // The merge in one assertion: `inventory: update` answers for
  // `products: update`, so the switch this user could previously see but not
  // touch — or not see at all — is now simply theirs to use.
  mockUseAuth.mockReturnValue(asInventoryOnlyManager());

  render(<UomConfigPage />);

  const toggle = await screen.findByRole("switch", { name: /units of measure/i });

  expect(toggle).not.toBeDisabled();
  expect(getProductSettings).toHaveBeenCalled();
});

it("keeps the UoM toggle usable when products rights are read-only but inventory can update", async () => {
  mockUseAuth.mockReturnValue(asInventoryManagerWithReadOnlyProducts());

  render(<UomConfigPage />);
  const toggle = await screen.findByRole("switch", { name: /units of measure/i });

  // `products: read` alone would disable this; the inventory grant supplies the
  // update right instead of the two shortfalls compounding.
  expect(toggle).not.toBeDisabled();
});

it("surfaces a failed products fetch rather than showing an empty screen", async () => {
  (getProductSettings as jest.Mock).mockRejectedValue(new Error("products 403"));

  render(<UomConfigPage />);
  expect(await screen.findByText(/products 403/i)).toBeInTheDocument();
});

// ── The hub keeps both screens reachable (NAP-216) ───────────────────────────

it("links to the units screen, where categories now live too", async () => {
  /* They left the sidebar to become cards here. This is where "a restructure
     must not lose a screen" is kept for them — nav-configs.test.ts deliberately
     no longer expects either route as a sidebar leaf. Categories became
     sections of the units screen, so one card reaches both. */
  render(<UomConfigPage />);

  const units = await screen.findByRole("link", { name: /units of measure/i });
  expect(units).toHaveAttribute("href", "/products/config/uom");
  expect(screen.queryByRole("link", { name: /unit categories/i })).not.toBeInTheDocument();
});

it("says the switch is off rather than leaving the cards looking live", async () => {
  /* Turning UoM off does not hide the cards — the screens still open, and
     hiding them would make the state unexplainable. It says so instead. */
  (getProductSettings as jest.Mock).mockResolvedValue({
    id: "s1",
    uom_enabled: false,
  });

  render(<UomConfigPage />);

  expect(
    await screen.findByText(/units of measure are off/i),
  ).toBeInTheDocument();
  // The card is still there — the control, so this is not passing against a
  // page that rendered nothing.
  expect(
    screen.getByRole("link", { name: /units of measure/i }),
  ).toBeInTheDocument();
});
