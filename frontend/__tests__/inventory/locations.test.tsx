import { render, screen, fireEvent, waitFor } from "@/test-utils";
import InventoryLocationsPage from "@/app/(dashboard)/inventory/config/locations/page";

jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/config/locations"),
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
    fetchStockLocations: jest.fn(),
    fetchStockLocationPage: jest.fn(),
    // The page reads warehouses to badge whichever location is a warehouse's
    // default stock location.
    fetchWarehouses: jest.fn(),
    createStockLocation: jest.fn(),
    updateStockLocation: jest.fn(),
    deleteStockLocation: jest.fn(),
  };
});

import {
  fetchStockLocations,
  fetchStockLocationPage,
  isStorageLocation,
  fetchWarehouses,
  createStockLocation,
  deleteStockLocation,
} from "@/lib/inventory";

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

const withPermissions = (permissions: string[]) => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "inventory", permissions }],
    },
    accessToken: "t",
  },
});

const STOCK = {
  id: "l1",
  name: "Stock",
  complete_name: "WH/Stock",
  usage: "internal",
  location_id: "l0",
  company_id: "c1",
  is_seed: true,
  is_shared: false,
};

const SHELF = {
  id: "l2",
  name: "Shelf 1",
  complete_name: "WH/Stock/Shelf 1",
  usage: "internal",
  location_id: "l1",
  company_id: "c1",
  is_seed: false,
  is_shared: false,
};

const VENDORS = {
  id: "v1",
  name: "Vendors",
  complete_name: "Vendors",
  usage: "supplier",
  location_id: null,
  company_id: null,
  is_seed: true,
  is_shared: true,
};

const WH_ROOT = {
  id: "l0",
  name: "WH",
  complete_name: "WH",
  usage: "view",
  location_id: null,
  company_id: "c1",
  is_seed: true,
  is_shared: false,
};

const WAREHOUSE = {
  id: "w1",
  name: "ATTS Warehouse",
  code: "WH",
  is_default: true,
  view_location_id: "l0",
  lot_stock_id: "l1",
  wh_input_stock_loc_id: null,
  in_type_id: null,
  out_type_id: null,
};


/* The table's page comes from the server now: storage locations only,
   searched by path, paged. Answered from the same rows the tree fetch returns,
   the way `locations_query(storage_only=True)` would. */
function serveLocationPage(
  rows: { name: string; complete_name: string | null }[],
) {
  (fetchStockLocationPage as jest.Mock).mockImplementation(
    async (p: { page: number; size: number; q?: string; storageOnly?: boolean }) => {
      const q = p.q?.toLowerCase();
      const hit = rows
        .filter((r) => !p.storageOnly || isStorageLocation(r as never))
        .filter(
          (r) =>
            !q ||
            r.name.toLowerCase().includes(q) ||
            (r.complete_name ?? "").toLowerCase().includes(q),
        );
      return {
        items: hit.slice((p.page - 1) * p.size, p.page * p.size),
        total: hit.length,
        page: p.page,
        size: p.size,
        pages: Math.max(1, Math.ceil(hit.length / p.size)),
      };
    },
  );
}
beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  (fetchStockLocations as jest.Mock).mockResolvedValue([
    WH_ROOT,
    STOCK,
    SHELF,
    VENDORS,
  ]);
  (fetchWarehouses as jest.Mock).mockResolvedValue([WAREHOUSE]);
  serveLocationPage([WH_ROOT, STOCK, SHELF, VENDORS]);
});

it("lists locations by their full path", async () => {
  render(<InventoryLocationsPage />);
  expect(await screen.findByText("WH/Stock")).toBeInTheDocument();
  expect(screen.getByText("WH/Stock/Shelf 1")).toBeInTheDocument();
});

it("keeps structural locations out of the list but in the parent picker", async () => {
  // Vendors and the WH view root are plumbing: undeletable, nothing is stocked
  // in them, and listing them buried the shelves that matter.
  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock");

  const table = screen.getByRole("table");
  expect(table).not.toHaveTextContent("Vendors");
  expect(screen.getByText(/2 structural hidden/i)).toBeInTheDocument();

  // Still parentable, which is the reason they are fetched at all.
  fireEvent.click(screen.getByRole("button", { name: /new shelf/i }));
  const parent = screen.getByLabelText(/parent shelf/i);
  expect(parent).toHaveTextContent("Vendors");
  expect(parent).toHaveTextContent("WH");
});

it("badges the warehouse's default stock location", async () => {
  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock");

  expect(screen.getByText("Default stock")).toBeInTheDocument();
});

it("marks seeded locations as built in, so their missing delete reads as intent", async () => {
  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock");

  expect(screen.getByText("Built in")).toBeInTheDocument();
});

it("never asks for a location type: every location made here is internal", async () => {
  /* View and transit are the system's own (the warehouse root, the two-step
     "In transit" hop), so neither the form nor the list offers a type. */
  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock");

  expect(screen.queryByRole("columnheader", { name: /type/i })).not.toBeInTheDocument();
  expect(screen.getByRole("table")).not.toHaveTextContent("Internal");

  fireEvent.click(screen.getByRole("button", { name: /new shelf/i }));
  expect(screen.queryByLabelText(/location type/i)).not.toBeInTheDocument();
});

it("creates a location under the chosen parent", async () => {
  (createStockLocation as jest.Mock).mockResolvedValue({
    ...SHELF,
    id: "l3",
    name: "Cellar",
    complete_name: "WH/Stock/Cellar",
  });

  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock");

  fireEvent.click(screen.getByRole("button", { name: /new shelf/i }));
  fireEvent.change(screen.getByLabelText(/name/i), {
    target: { value: "Cellar" },
  });
  fireEvent.change(screen.getByLabelText(/parent shelf/i), {
    target: { value: "l1" },
  });
  fireEvent.click(screen.getByRole("button", { name: /create shelf/i }));

  await waitFor(() =>
    expect(createStockLocation).toHaveBeenCalledWith({
      name: "Cellar",
      location_id: "l1",
    }),
  );
});

it("surfaces a server rejection instead of silently failing", async () => {
  (createStockLocation as jest.Mock).mockRejectedValue(
    new Error('A shelf named "Shelf 1" already exists under this parent.'),
  );

  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock");

  fireEvent.click(screen.getByRole("button", { name: /new shelf/i }));
  fireEvent.change(screen.getByLabelText(/name/i), {
    target: { value: "Shelf 1" },
  });
  fireEvent.click(screen.getByRole("button", { name: /create shelf/i }));

  expect(await screen.findByText(/already exists under this parent/i))
    .toBeInTheDocument();
});

it("deletes a location that is neither shared nor seeded", async () => {
  (deleteStockLocation as jest.Mock).mockResolvedValue(undefined);

  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock/Shelf 1");

  // Only the plain shelf offers delete — WH/Stock is seeded, Vendors is shared.
  const deleteButtons = screen.getAllByTitle("Delete");
  expect(deleteButtons).toHaveLength(1);

  fireEvent.click(deleteButtons[0]);
  fireEvent.click(screen.getByRole("button", { name: /delete shelf/i }));

  await waitFor(() => expect(deleteStockLocation).toHaveBeenCalledWith("l2"));
});

it("hides create and edit controls without configure rights", async () => {
  mockUseAuth.mockReturnValue(withPermissions(["read", "create", "update"]));

  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock");

  expect(
    screen.queryByRole("button", { name: /new shelf/i }),
  ).not.toBeInTheDocument();
  expect(screen.queryByTitle("Edit")).not.toBeInTheDocument();
});

it("shows configure controls but no delete for a manager", async () => {
  mockUseAuth.mockReturnValue(
    withPermissions(["read", "create", "update", "configure"]),
  );

  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock");

  expect(
    screen.getByRole("button", { name: /new shelf/i }),
  ).toBeInTheDocument();
  expect(screen.queryByTitle("Delete")).not.toBeInTheDocument();
});

it("offers edit on every row it lists", async () => {
  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock");

  // Two rows listed (WH/Stock, Shelf 1) and both are renameable — the rows that
  // were read-only are the structural ones, which are no longer listed at all.
  expect(screen.getAllByTitle("Edit")).toHaveLength(2);
});

it("filters the list by search", async () => {
  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock/Shelf 1");

  fireEvent.change(screen.getByPlaceholderText(/search shelves/i), {
    target: { value: "shelf" },
  });

  await waitFor(() =>
    expect(screen.queryByText("WH/Stock")).not.toBeInTheDocument(),
  );
  expect(screen.getByText("WH/Stock/Shelf 1")).toBeInTheDocument();
  expect(fetchStockLocationPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: "shelf", page: 1, storageOnly: true }),
  );
});

it("does not surface a structural location through search either", async () => {
  // Search narrows what is listed; it is not a back door to the rows the list
  // deliberately leaves out.
  render(<InventoryLocationsPage />);
  await screen.findByText("WH/Stock");

  fireEvent.change(screen.getByPlaceholderText(/search shelves/i), {
    target: { value: "vendors" },
  });

  expect(await screen.findByText(/no results for "vendors"/i)).toBeInTheDocument();
  expect(screen.queryByText("Vendors")).not.toBeInTheDocument();
});
