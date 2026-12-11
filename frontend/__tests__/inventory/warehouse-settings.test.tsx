import { render, screen, fireEvent, waitFor } from "@/test-utils";
import WarehousesPage from "@/app/(dashboard)/inventory/config/warehouses/page";

/**
 * Warehouse Management (Figma sweep).
 *
 * Two things live here that did not before:
 *
 * * **The list is a table**, like every other board. It was the one config
 *   screen still rendering cards, which is why it read as a different app.
 * * **Storage Locations moved here from Inventory Settings.** It decides
 *   whether a warehouse has shelves at all, so it belongs beside the
 *   warehouses — and it is the switch that puts Locations in the sidebar, which
 *   is exactly what someone on this page is looking for.
 *
 * The cache invalidation is the part worth guarding: the sidebar reads this
 * flag from a react-query cache with a 60s staleTime, so without it the
 * Locations entry would not appear until that expired (NAP-155).
 */

jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/config/warehouses"),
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
    fetchWarehouses: jest.fn(),
    fetchPickingTypes: jest.fn(),
    getInventorySettings: jest.fn(),
    updateInventorySettings: jest.fn(),
    createWarehouse: jest.fn(),
    updateWarehouse: jest.fn(),
    deleteWarehouse: jest.fn(),
  };
});

import {
  fetchPickingTypes,
  fetchWarehouses,
  getInventorySettings,
  updateInventorySettings,
  updateWarehouse,
} from "@/lib/inventory";

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

/** Inventory User: read/create/update, but NOT configure. */
const asOperator = () => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [
        { app_name: "inventory", permissions: ["read", "create", "update"] },
      ],
    },
    accessToken: "t",
  },
});

const WAREHOUSE = (over: Record<string, unknown> = {}) => ({
  id: "w1",
  name: "Main",
  code: "WH",
  is_default: true,
  view_location_id: "l0",
  lot_stock_id: "l1",
  wh_input_stock_loc_id: "l2",
  in_type_id: "t1",
  out_type_id: "t2",
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  (fetchWarehouses as jest.Mock).mockResolvedValue([WAREHOUSE()]);
  (fetchPickingTypes as jest.Mock).mockResolvedValue([
    {
      id: "t1",
      name: "Receipts",
      code: "incoming",
      sequence_code: "IN",
      warehouse_id: "w1",
      sequence: 0,
      sequence_number: 0,
      two_step: false,
      warehouse_name: "Main",
      default_location_src_id: null,
      default_location_dest_id: null,
    },
  ]);
  (getInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: true,
    expiry_horizon_days: null,
  });
});

// ── The list is a table ───────────────────────────────────────────────────────

it("lists warehouses as a table, not cards", async () => {
  render(<WarehousesPage />);
  await screen.findByRole("table");

  for (const header of ["Name", "Code", "Operation Types"]) {
    expect(screen.getByRole("columnheader", { name: header })).toBeInTheDocument();
  }
  expect(screen.getByText("WH")).toBeInTheDocument();
  expect(screen.getByText(/Receipts \(IN\)/)).toBeInTheDocument();
});

it("keeps rename in the row, saving on blur", async () => {
  (updateWarehouse as jest.Mock).mockResolvedValue(WAREHOUSE({ name: "Depot" }));
  render(<WarehousesPage />);

  const field = await screen.findByLabelText("Name for WH");
  fireEvent.blur(field, { target: { value: "Depot" } });

  await waitFor(() =>
    expect(updateWarehouse).toHaveBeenCalledWith("w1", { name: "Depot" }),
  );
});

it("warns when a warehouse has no operation types", async () => {
  (fetchPickingTypes as jest.Mock).mockResolvedValue([]);
  render(<WarehousesPage />);

  // Without one, nothing can move through it — that is worth saying in the row
  // rather than leaving the cell blank.
  expect(await screen.findByText(/can't move through/i)).toBeInTheDocument();
});

// ── Storage Locations, moved here ─────────────────────────────────────────────

it("shows the storage locations toggle in its current state", async () => {
  render(<WarehousesPage />);
  // The switch renders before the settings land, and reads false until they do,
  // so wait for the load rather than for the control.
  await screen.findByRole("table");
  const toggle = screen.getByRole("switch", { name: /^shelves$/i });
  await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
});

it("turning it off saves it", async () => {
  (updateInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: false,
  });
  render(<WarehousesPage />);
  await screen.findByRole("table");

  const toggle = screen.getByRole("switch", { name: /^shelves$/i });
  await waitFor(() => expect(toggle).not.toBeDisabled());
  fireEvent.click(toggle);

  await waitFor(() =>
    expect(updateInventorySettings).toHaveBeenCalledWith({
      storage_locations: false,
    }),
  );
  await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "false"));
});

it("rolls the toggle back when the save fails", async () => {
  (updateInventorySettings as jest.Mock).mockRejectedValue(
    new Error("Forbidden"),
  );
  render(<WarehousesPage />);
  await screen.findByRole("table");

  const toggle = screen.getByRole("switch", { name: /^shelves$/i });
  await waitFor(() => expect(toggle).not.toBeDisabled());
  fireEvent.click(toggle);

  // Optimistic means it flips instantly; a failure has to put it back, or the
  // screen claims a setting the server never took.
  expect(await screen.findByText(/forbidden/i)).toBeInTheDocument();
  await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
});

it("disables the toggle without configure rights", async () => {
  mockUseAuth.mockReturnValue(asOperator());
  render(<WarehousesPage />);

  const toggle = await screen.findByRole("switch", {
    name: /^shelves$/i,
  });
  expect(toggle).toBeDisabled();
});

