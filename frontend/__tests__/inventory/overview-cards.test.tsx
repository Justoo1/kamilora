import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { InventoryOverview } from "@/app/(dashboard)/inventory/components/InventoryOverview";

/** Operation-type cards on the Inventory Overview (NAP-157). */

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/inventory"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchStockQuantSummary: jest.fn(),
    fetchStockLocationPage: jest.fn(),
    fetchStockLocations: jest.fn(),
    fetchTransferPage: jest.fn(),
    fetchOperationTypeOverview: jest.fn(),
  };
});

import {
  fetchOperationTypeOverview,
  fetchStockLocations,
  fetchStockQuantSummary,
  fetchStockLocationPage,
  fetchTransferPage,
} from "@/lib/inventory";

/** The Overview's tiles read counts, not rows: a total from each list. */
const counted = (total: number) => ({
  items: [],
  total,
  page: 1,
  size: 1,
  pages: 1,
});
const summary = (quantity: string) => ({
  rows: 0,
  quantity,
  reserved_quantity: "0",
  available_quantity: quantity,
});

const card = (over: Record<string, unknown> = {}) => ({
  picking_type_id: "t1",
  name: "Receipts",
  code: "incoming",
  warehouse_name: "Main Warehouse",
  process_count: 0,
  late_count: 0,
  backorder_count: 0,
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  (fetchStockQuantSummary as jest.Mock).mockResolvedValue(summary("0"));
  (fetchStockLocations as jest.Mock).mockResolvedValue([]);
  (fetchTransferPage as jest.Mock).mockResolvedValue(counted(0));
  (fetchStockLocationPage as jest.Mock).mockResolvedValue(counted(0));
  (fetchOperationTypeOverview as jest.Mock).mockResolvedValue([card()]);
});

it("renders a card per operation type with its three counts", async () => {
  (fetchOperationTypeOverview as jest.Mock).mockResolvedValue([
    card({ process_count: 7, late_count: 2, backorder_count: 1 }),
    card({
      picking_type_id: "t2",
      name: "Delivery Orders",
      code: "outgoing",
      process_count: 3,
      late_count: 0,
      backorder_count: 0,
    }),
  ]);

  render(<InventoryOverview />);

  expect(await screen.findByText("Receipts")).toBeInTheDocument();
  expect(screen.getByText("Delivery Orders")).toBeInTheDocument();
  expect(screen.getByText("7")).toBeInTheDocument();
  expect(screen.getByText("2 late")).toBeInTheDocument();
  expect(screen.getByText("1 backorder")).toBeInTheDocument();
  expect(screen.getByText("0 backorders")).toBeInTheDocument();
});

it("fetches the counts in one request, not one per card", async () => {
  (fetchOperationTypeOverview as jest.Mock).mockResolvedValue([
    card(),
    card({ picking_type_id: "t2", name: "Delivery Orders", code: "outgoing" }),
    card({ picking_type_id: "t3", name: "Internal", code: "internal" }),
  ]);

  render(<InventoryOverview />);
  await screen.findByText("Internal");

  expect(fetchOperationTypeOverview).toHaveBeenCalledTimes(1);
});

it("names the warehouse a type belongs to", async () => {
  render(<InventoryOverview />);
  expect(await screen.findByText(/Main Warehouse/)).toBeInTheDocument();
});

it("shows zeroes rather than an empty card", async () => {
  render(<InventoryOverview />);

  await screen.findByText("Receipts");
  expect(screen.getByText("0 late")).toBeInTheDocument();
  expect(screen.getByText("0 backorders")).toBeInTheDocument();
});

it("says so plainly when the tenant has no operation types", async () => {
  (fetchOperationTypeOverview as jest.Mock).mockResolvedValue([]);

  render(<InventoryOverview />);

  expect(await screen.findByText(/no operation types yet/i)).toBeInTheDocument();
});

it("links the process count to the list filtered by operation type", async () => {
  (fetchOperationTypeOverview as jest.Mock).mockResolvedValue([
    card({ process_count: 4 }),
  ]);

  render(<InventoryOverview />);
  fireEvent.click(await screen.findByText("4"));

  await waitFor(() =>
    expect(mockPush).toHaveBeenCalledWith(
      "/inventory/receipts?picking_type_id=t1",
    ),
  );
});

it("sends an outgoing type to the deliveries board", async () => {
  (fetchOperationTypeOverview as jest.Mock).mockResolvedValue([
    card({
      picking_type_id: "t2",
      name: "Delivery Orders",
      code: "outgoing",
      process_count: 5,
    }),
  ]);

  render(<InventoryOverview />);
  fireEvent.click(await screen.findByText("5"));

  await waitFor(() =>
    expect(mockPush).toHaveBeenCalledWith(
      "/inventory/deliveries?picking_type_id=t2",
    ),
  );
});

it("links an internal type like any other", async () => {
  /* This asserted the opposite until NAP-199, and it was right when written:
     internal transfers had no board, so the count was deliberately dead rather
     than a link to a 404. The board arrived with NAP-185 and the card did not
     catch up — leaving a card with three numbers and nothing to click, which
     read as broken rather than as a limitation. */
  (fetchOperationTypeOverview as jest.Mock).mockResolvedValue([
    card({
      picking_type_id: "t3",
      name: "Internal Transfers",
      code: "internal",
      process_count: 2,
    }),
  ]);

  render(<InventoryOverview />);
  fireEvent.click(await screen.findByText("2"));

  expect(mockPush).toHaveBeenCalledWith(
    "/inventory/internal-transfers?picking_type_id=t3",
  );
});

it("surfaces a failure instead of rendering half a dashboard", async () => {
  (fetchOperationTypeOverview as jest.Mock).mockRejectedValue(
    new Error("overview unavailable"),
  );

  render(<InventoryOverview />);

  expect(await screen.findByText(/overview unavailable/i)).toBeInTheDocument();
});
