import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { InventoryOverview } from "@/app/(dashboard)/inventory/components/InventoryOverview";

/**
 * The expiring-stock card on the Inventory Overview (NAP-207).
 *
 * Expiry was recorded per batch and flagged on screen, but only for somebody
 * already looking at the batch register. This is the half that goes and finds
 * them — the same numbers the daily digest email sends, from the same endpoint.
 */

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
    fetchExpiringBatches: jest.fn(),
  };
});

import {
  fetchExpiringBatches,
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
const quantSummary = (quantity: string) => ({
  rows: 0,
  quantity,
  reserved_quantity: "0",
  available_quantity: quantity,
});

const row = (over: Record<string, unknown> = {}) => ({
  lot_id: "l1",
  lot_name: "RGB-2411",
  product_name: "Reagent B",
  expires_on: "2026-10-01",
  quantity: "40",
  days_left: 17,
  expired: false,
  horizon_days: 30,
  ...over,
});

const summary = (over: Record<string, unknown> = {}) => ({
  total: 1,
  expired: 0,
  rows: [row()],
  forced_within_days: null,
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  (fetchStockQuantSummary as jest.Mock).mockResolvedValue(quantSummary("0"));
  (fetchStockLocations as jest.Mock).mockResolvedValue([]);
  (fetchTransferPage as jest.Mock).mockResolvedValue(counted(0));
  (fetchStockLocationPage as jest.Mock).mockResolvedValue(counted(0));
  (fetchOperationTypeOverview as jest.Mock).mockResolvedValue([]);
  (fetchExpiringBatches as jest.Mock).mockResolvedValue(summary({ total: 0, rows: [] }));
});

it("names the batch, the product and how long is left", async () => {
  (fetchExpiringBatches as jest.Mock).mockResolvedValue(summary());

  render(<InventoryOverview />);

  expect(await screen.findByText("Expiring stock")).toBeInTheDocument();
  expect(screen.getByText("Reagent B")).toBeInTheDocument();
  expect(screen.getByText("RGB-2411")).toBeInTheDocument();
  expect(screen.getByText("in 17d")).toBeInTheDocument();
});

it("does not claim a single window it cannot know (NAP-208)", async () => {
  /* Each batch is measured against its own category's horizon, so there is no
     one number the header could honestly print — and "within 30 days" above a
     row flagged at 180 would be a lie the UI told on the API's behalf. */
  (fetchExpiringBatches as jest.Mock).mockResolvedValue(
    summary({
      total: 2,
      rows: [
        row({ lot_id: "l1", days_left: 84, horizon_days: 180 }),
        row({ lot_id: "l2", days_left: 12, horizon_days: 30 }),
      ],
    }),
  );

  render(<InventoryOverview />);

  expect(await screen.findByText("batches nearing expiry")).toBeInTheDocument();
  expect(screen.queryByText(/within \d+ days/i)).not.toBeInTheDocument();
});

it("can say why a batch 84 days out is being flagged", async () => {
  /* Without it a six-month category reads as a bug to anyone who remembers
     the warning being 30 days. */
  (fetchExpiringBatches as jest.Mock).mockResolvedValue(
    summary({ rows: [row({ days_left: 84, horizon_days: 180 })] }),
  );

  render(<InventoryOverview />);

  expect(await screen.findByTitle("This category warns 180 days ahead"))
    .toBeInTheDocument();
});

it("calls out what has already gone out of date separately", async () => {
  /* A different job from "expiring soon": stock already past its date, still
     on the shelf, needs a decision today rather than a diary note. */
  (fetchExpiringBatches as jest.Mock).mockResolvedValue(
    summary({
      total: 3,
      expired: 2,
      rows: [
        row({ lot_id: "l1", lot_name: "RGB-1001", days_left: -4, expired: true }),
        row({ lot_id: "l2", lot_name: "RGB-1002", days_left: -1, expired: true }),
        row({ lot_id: "l3", lot_name: "RGB-2411" }),
      ],
    }),
  );

  render(<InventoryOverview />);

  expect(await screen.findByText("· 2 already expired")).toBeInTheDocument();
  expect(screen.getByText("expired 4d ago")).toBeInTheDocument();
});

it("says how many it could not fit rather than quietly showing four", async () => {
  (fetchExpiringBatches as jest.Mock).mockResolvedValue(
    summary({
      total: 9,
      rows: [
        row({ lot_id: "l1" }),
        row({ lot_id: "l2" }),
        row({ lot_id: "l3" }),
        row({ lot_id: "l4" }),
      ],
    }),
  );

  render(<InventoryOverview />);

  expect(await screen.findByText("and 5 more")).toBeInTheDocument();
});

it("stays off the page entirely when nothing is expiring", async () => {
  /* A card reading "0 batches expiring" every day is a permanent reassurance
     nobody reads, and it would sit there on every tenant that tracks nothing
     by batch. */
  render(<InventoryOverview />);

  await waitFor(() => expect(fetchExpiringBatches).toHaveBeenCalled());

  expect(screen.queryByText("Expiring stock")).not.toBeInTheDocument();
});

it("survives the expiry lookup failing", async () => {
  /* It loads after the main overview and in its own try/catch on purpose: a
     broken card must not take down the counts people came for. */
  (fetchExpiringBatches as jest.Mock).mockRejectedValue(new Error("boom"));
  (fetchOperationTypeOverview as jest.Mock).mockResolvedValue([
    {
      picking_type_id: "t1",
      name: "Receipts",
      code: "incoming",
      warehouse_name: "Main Warehouse",
      process_count: 0,
      late_count: 0,
      backorder_count: 0,
    },
  ]);

  render(<InventoryOverview />);

  expect(await screen.findByText("Receipts")).toBeInTheDocument();
  expect(screen.queryByText("Expiring stock")).not.toBeInTheDocument();
});

it("sends you to the batch register showing the same set", async () => {
  /* The card is a prompt, not a workspace — acting on a batch happens where
     the batch lives, and it must arrive showing the same set.
     `expiring=1` is a flag rather than a window: with a horizon per category
     there is no single number that would reproduce this list. */
  (fetchExpiringBatches as jest.Mock).mockResolvedValue(summary());

  render(<InventoryOverview />);

  fireEvent.click(await screen.findByText("Open the batch register"));

  expect(mockPush).toHaveBeenCalledWith("/inventory/lots?expiring=1");
});
