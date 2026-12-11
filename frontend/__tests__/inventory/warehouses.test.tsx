import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import WarehousesPage from "@/app/(dashboard)/inventory/config/warehouses/page";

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
    createWarehouse: jest.fn(),
    updateWarehouse: jest.fn(),
    deleteWarehouse: jest.fn(),
  };
});

import {
  createWarehouse,
  deleteWarehouse,
  fetchPickingTypes,
  fetchWarehouses,
  getInventorySettings,
  updateWarehouse,
} from "@/lib/inventory";

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

/** Read + operate, but no configure and no delete. */
const asOperator = () => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "inventory", permissions: ["read", "create", "update"] }],
    },
    accessToken: "t",
  },
});

const warehouse = (over: Record<string, unknown> = {}) => ({
  id: "w1",
  name: "Main Warehouse",
  code: "WH",
  is_default: true,
  view_location_id: "l0",
  lot_stock_id: "l1",
  wh_input_stock_loc_id: "l2",
  in_type_id: "t1",
  out_type_id: "t2",
  ...over,
});

const pickingType = (over: Record<string, unknown> = {}) => ({
  id: "t1",
  name: "Receipts",
  code: "incoming",
  sequence: 1,
  sequence_code: "IN",
  sequence_number: 0,
  warehouse_id: "w1",
  warehouse_name: "Main Warehouse",
  default_location_src_id: "v1",
  default_location_dest_id: "l1",
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  (fetchWarehouses as jest.Mock).mockResolvedValue([warehouse()]);
  (fetchPickingTypes as jest.Mock).mockResolvedValue([
    pickingType(),
    pickingType({ id: "t2", name: "Delivery Orders", code: "outgoing", sequence_code: "OUT" }),
  ]);
  // Storage locations already on, so the NAP-153 warning path stays out of the
  // way of every other test on this page.
  (getInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: true,
  });
});

it("lists a warehouse with its code and operation types", async () => {
  render(<WarehousesPage />);
  await screen.findByText("WH");

  expect(screen.getByText("Default")).toBeInTheDocument();
  expect(
    screen.getByText(/Receipts \(IN\) · Delivery Orders \(OUT\)/),
  ).toBeInTheDocument();
});

it("creates a warehouse from name and code", async () => {
  (createWarehouse as jest.Mock).mockResolvedValue(warehouse({ id: "w2" }));

  render(<WarehousesPage />);
  await screen.findByText("WH");

  fireEvent.click(screen.getByRole("button", { name: /new warehouse/i }));
  fireEvent.change(screen.getByLabelText("Name"), {
    target: { value: "Lab Store" },
  });
  fireEvent.change(screen.getByLabelText("Code"), { target: { value: "lab" } });
  fireEvent.click(screen.getByRole("button", { name: /^create$/i }));

  await waitFor(() =>
    // Upper-cased as you type, because the code is a namespace not a label.
    expect(createWarehouse).toHaveBeenCalledWith({ name: "Lab Store", code: "LAB" }),
  );
});

it("surfaces a duplicate code rejection", async () => {
  (createWarehouse as jest.Mock).mockRejectedValue(
    new Error("A warehouse with code 'WH' already exists."),
  );

  render(<WarehousesPage />);
  await screen.findByText("WH");

  fireEvent.click(screen.getByRole("button", { name: /new warehouse/i }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Dup" } });
  fireEvent.change(screen.getByLabelText("Code"), { target: { value: "WH" } });
  fireEvent.click(screen.getByRole("button", { name: /^create$/i }));

  expect(await screen.findByText(/already exists/i)).toBeInTheDocument();
});

it("renames a warehouse on blur", async () => {
  (updateWarehouse as jest.Mock).mockResolvedValue(warehouse({ name: "Renamed" }));

  render(<WarehousesPage />);
  await screen.findByText("WH");

  const input = screen.getByLabelText(/name for WH/i);
  fireEvent.change(input, { target: { value: "Renamed" } });
  fireEvent.blur(input);

  await waitFor(() =>
    expect(updateWarehouse).toHaveBeenCalledWith("w1", { name: "Renamed" }),
  );
});

it("promotes a non-default warehouse", async () => {
  (fetchWarehouses as jest.Mock).mockResolvedValue([
    warehouse(),
    warehouse({ id: "w2", name: "Second", code: "SEC", is_default: false }),
  ]);
  (updateWarehouse as jest.Mock).mockResolvedValue(warehouse({ id: "w2" }));

  render(<WarehousesPage />);
  await screen.findByText("SEC");

  fireEvent.click(screen.getByRole("button", { name: /make default/i }));

  await waitFor(() =>
    expect(updateWarehouse).toHaveBeenCalledWith("w2", { is_default: true }),
  );
});

it("shows Default in the column where the other rows offer Make default", async () => {
  (fetchWarehouses as jest.Mock).mockResolvedValue([
    warehouse(),
    warehouse({ id: "w2", name: "Second", code: "SEC", is_default: false }),
  ]);

  render(<WarehousesPage />);
  await screen.findByText("SEC");
  const actionsCell = (code: string) => {
    const row = screen.getByText(code).closest("tr") as HTMLElement;
    return Array.from(row.querySelectorAll("td")).at(-1) as HTMLElement;
  };

  expect(within(actionsCell("WH")).getByText("Default")).toBeInTheDocument();
  expect(
    within(actionsCell("WH")).queryByRole("button", { name: /make default/i }),
  ).not.toBeInTheDocument();
  expect(
    within(actionsCell("SEC")).getByRole("button", { name: /make default/i }),
  ).toBeInTheDocument();
});

it("shows why a delete was refused", async () => {
  (deleteWarehouse as jest.Mock).mockRejectedValue(
    new Error("Main Warehouse has 3 transfer(s) against it."),
  );

  render(<WarehousesPage />);
  await screen.findByText("WH");

  fireEvent.click(screen.getByLabelText(/delete Main Warehouse/i));
  fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));

  expect(await screen.findByText(/3 transfer\(s\) against it/i)).toBeInTheDocument();
});

it("warns when a warehouse has no operation types", async () => {
  (fetchPickingTypes as jest.Mock).mockResolvedValue([]);

  render(<WarehousesPage />);
  await screen.findByText("WH");

  expect(screen.getByText(/stock can't move through this warehouse/i)).toBeInTheDocument();
});

it("says so plainly when there are no warehouses", async () => {
  (fetchWarehouses as jest.Mock).mockResolvedValue([]);

  render(<WarehousesPage />);

  expect(await screen.findByText(/no warehouses yet/i)).toBeInTheDocument();
  expect(
    screen.getByText(/stock can't be received until one exists/i),
  ).toBeInTheDocument();
});

it("is read-only without configure rights", async () => {
  mockUseAuth.mockReturnValue(asOperator());

  render(<WarehousesPage />);
  await screen.findByText("WH");

  expect(
    screen.queryByRole("button", { name: /new warehouse/i }),
  ).not.toBeInTheDocument();
  expect(screen.queryByLabelText(/name for WH/i)).not.toBeInTheDocument();
  expect(
    screen.getByText(/need inventory configuration rights/i),
  ).toBeInTheDocument();
});

// ── NAP-153: creating a warehouse auto-enables storage locations ──────────────
//
// The flip happens server-side, inside the create call. These tests are about
// the warning that precedes it — shown only when something is actually about to
// change, and never the mechanism that changes it.

/** Put the tenant in the state where creating a warehouse would flip the flag. */
const withStorageLocationsOff = () =>
  (getInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: false,
  });

async function openCreateForm() {
  await screen.findByText("WH");
  fireEvent.click(screen.getByRole("button", { name: /new warehouse/i }));
  // Exact labels: the row inputs are labelled "Name for WH", which a loose
  // /name/i would also match.
  fireEvent.change(screen.getByLabelText("Name"), {
    target: { value: "Lab Store" },
  });
  fireEvent.change(screen.getByLabelText("Code"), { target: { value: "LAB" } });
}

it("warns before creating when storage locations are off", async () => {
  withStorageLocationsOff();
  (createWarehouse as jest.Mock).mockResolvedValue({});

  render(<WarehousesPage />);
  await openCreateForm();
  fireEvent.click(screen.getByRole("button", { name: /^create$/i }));

  expect(
    await screen.findByText(/also turn on shelves/i),
  ).toBeInTheDocument();
  // Nothing has been created yet — the warning comes first.
  expect(createWarehouse).not.toHaveBeenCalled();
});

it("creates the warehouse once the warning is confirmed", async () => {
  withStorageLocationsOff();
  (createWarehouse as jest.Mock).mockResolvedValue({});

  render(<WarehousesPage />);
  await openCreateForm();
  fireEvent.click(screen.getByRole("button", { name: /^create$/i }));
  await screen.findByText(/also turn on shelves/i);

  fireEvent.click(screen.getByRole("button", { name: /create warehouse/i }));

  await waitFor(() =>
    expect(createWarehouse).toHaveBeenCalledWith({
      name: "Lab Store",
      code: "LAB",
    }),
  );
});

it("creates nothing when the warning is cancelled", async () => {
  withStorageLocationsOff();

  render(<WarehousesPage />);
  await openCreateForm();
  fireEvent.click(screen.getByRole("button", { name: /^create$/i }));
  await screen.findByText(/also turn on shelves/i);

  fireEvent.click(screen.getByRole("button", { name: /^cancel$/i }));

  await waitFor(() =>
    expect(
      screen.queryByText(/also turn on shelves/i),
    ).not.toBeInTheDocument(),
  );
  expect(createWarehouse).not.toHaveBeenCalled();
  // Back to the form with the draft intact, rather than discarding what was
  // typed on the way to a warning the user then declined.
  expect(screen.getByLabelText("Name")).toHaveValue("Lab Store");
  expect(screen.getByLabelText("Code")).toHaveValue("LAB");
});

it("does not warn when storage locations are already on", async () => {
  // beforeEach already has the flag on.
  (createWarehouse as jest.Mock).mockResolvedValue({});

  render(<WarehousesPage />);
  await openCreateForm();
  fireEvent.click(screen.getByRole("button", { name: /^create$/i }));

  // Straight through, no warning.
  await waitFor(() => expect(createWarehouse).toHaveBeenCalled());
  expect(
    screen.queryByText(/also turn on shelves/i),
  ).not.toBeInTheDocument();
});
